from pkbot.actions import ActionFold, ActionCall, ActionCheck, ActionRaise, ActionBid
from pkbot.states import GameInfo, PokerState
from pkbot.base import BaseBot
from pkbot.runner import parse_args, run_bot

import random
from treys import Card, Evaluator

class Player(BaseBot):
    def __init__(self) -> None:
        self.evaluator = Evaluator()
        
        # --- Memory & Profiling Variables ---
        self.opp_aggressions = 0
        self.opp_opportunities = 0
        self.maniac_index = 0.0
        
        # --- Current Hand State ---
        self.is_bluffing_hand = False
        self.last_street = None
        self.last_opp_wager = 0

    def on_hand_start(self, game_info: GameInfo, current_state: PokerState) -> None:
        # 10% chance to run a randomized, aggressive bluff to obfuscate our strategy
        self.is_bluffing_hand = random.random() < 0.10
        
        # Reset tracking for the new hand
        self.last_street = None
        self.last_opp_wager = 0

    def on_hand_end(self, game_info: GameInfo, current_state: PokerState) -> None:
        # Calculate how crazy the opponent is (0.0 to 1.0)
        if self.opp_opportunities > 0:
            self.maniac_index = self.opp_aggressions / self.opp_opportunities
            
        # Decay the history slightly (rolling average) to prevent reverse-trapping
        self.opp_aggressions *= 0.95
        self.opp_opportunities *= 0.95

    def _get_rank(self, card_str: str) -> int:
        rank_char = card_str[0]
        if rank_char.isdigit():
            return int(rank_char)
        return {'T': 10, 'J': 11, 'Q': 12, 'K': 13, 'A': 14}[rank_char]

    def _evaluate_preflop(self, my_cards: list[str]) -> int:
        card1, card2 = my_cards[0], my_cards[1]
        rank1, rank2 = self._get_rank(card1), self._get_rank(card2)
        suit1, suit2 = card1[1], card2[1]
        
        score = rank1 + rank2
        if rank1 == rank2:
            if rank1 >= 10: score += 14
            elif rank1 >= 7: score += 8
            else: score += 3
        else:
            if suit1 == suit2: score += 4
            gap = abs(rank1 - rank2)
            if gap == 1: score += 1
            elif gap == 2: score += 0
            elif gap >= 3: score -= (gap - 2)
                
        if score >= 30: return 1
        elif score >= 24: return 2
        elif score >= 18: return 3
        elif score >= 13: return 4
        else: return 5                             

    def get_move(self, game_info: GameInfo, current_state: PokerState):
        my_cards_str = current_state.my_hand
        board_str = current_state.board
        street = current_state.street
        pot = current_state.pot
        
        # Determine if we have enough data to label them a maniac using built-in round_num
        is_maniac = (self.maniac_index > 0.5) and (game_info.round_num > 10)
        
        # --- Memory Tracking (Post-Flop Aggression) ---
        if street not in ['pre-flop', 'auction']:
            if street != self.last_street:
                self.last_opp_wager = 0
                self.last_street = street
            
            wager_delta = current_state.opp_wager - self.last_opp_wager
            if wager_delta > 0:
                self.opp_opportunities += 1
                # If they bet more than 50% of the pot, they are being hyper-aggressive
                if wager_delta > (pot * 0.5):
                    self.opp_aggressions += 1
            self.last_opp_wager = current_state.opp_wager

        # ==========================================
        # 1. PRE-FLOP STRATEGY
        # ==========================================
        if street == 'pre-flop':
            tier = self._evaluate_preflop(my_cards_str)
            
            # If we rolled our 10% bluff, treat our hand as Tier 1 to confuse trackers
            if self.is_bluffing_hand and not is_maniac:
                tier = 1 

            if tier == 1:
                # TRAP MODE: If they are a maniac, just call pre-flop to let them hang themselves
                if is_maniac:
                    if current_state.can_act(ActionCall): return ActionCall()
                    if current_state.can_act(ActionCheck): return ActionCheck()
                
                # STANDARD: Raise for value
                if current_state.can_act(ActionRaise):
                    min_r, max_r = current_state.raise_bounds
                    return ActionRaise(min(min_r + 200, max_r))
                if current_state.can_act(ActionCall): return ActionCall()
                return ActionCheck()
                
            elif tier <= 3:
                # Playable hands: Call reasonable bets, stretch cost limit if we are bluffing
                limit = 80 if not self.is_bluffing_hand else 150
                if current_state.cost_to_call <= limit:
                    if current_state.can_act(ActionCall): return ActionCall()
                    if current_state.can_act(ActionCheck): return ActionCheck()
                    
            elif tier == 4:
                if current_state.cost_to_call <= 40:
                    if current_state.can_act(ActionCall): return ActionCall()
                    if current_state.can_act(ActionCheck): return ActionCheck()
            
            if current_state.can_act(ActionCheck): return ActionCheck()
            return ActionFold()

        # --- Convert cards for Treys (Post-Flop onwards) ---
        treys_hand = [Card.new(c) for c in my_cards_str]
        treys_board = [Card.new(c) for c in board_str]
        hand_rank = self.evaluator.evaluate(treys_board, treys_hand)
        rank_class = self.evaluator.get_rank_class(hand_rank)

        # ==========================================
        # 2. SNEAK PEEK AUCTION STRATEGY
        # ==========================================
        if street == 'auction':
            tier = self._evaluate_preflop(my_cards_str)
            
            # If bluffing, bid high to fake a drawing/strong hand
            if self.is_bluffing_hand:
                return ActionBid(min(200, current_state.my_chips))
                
            if rank_class <= 4:
                bid_amt = min(2, current_state.my_chips) # We have the nuts, no info needed
            elif rank_class == 9:
                bid_amt = 0 # Trash, don't pay anything
            else:
                # Marginal hand: 
                if is_maniac and tier <= 3:
                    # TAX MODE: Force them to pay at least 150 chips into the pot to see our cards
                    bid_amt = min(450, current_state.my_chips)
                else:
                    # Standard info gathering
                    bid_amt = min(300, current_state.my_chips)
                
            return ActionBid(bid_amt)

        # ==========================================
        # 3. POST-FLOP STRATEGY
        # ==========================================
        playing_cautious = False
        if current_state.opp_revealed_cards:
            opp_card = current_state.opp_revealed_cards[0]
            if self._get_rank(opp_card) >= 13 and rank_class >= 8:
                playing_cautious = True

        # If bluffing, artificially pretend our hand is a Class 6 (Good hand) to fire bets
        if self.is_bluffing_hand and not is_maniac:
            # Abort the bluff if they re-raise massively (don't spew stack)
            if current_state.cost_to_call > pot * 0.5:
                self.is_bluffing_hand = False 
            else:
                rank_class = min(rank_class, 6)

        # Class 6 or lower (Three of a Kind, Straight, Flush, etc.)
        if rank_class <= 6:
            if is_maniac:
                # TRAP MODE: Let them bet into our monster hand, just call until the River
                if street != 'river':
                    if current_state.can_act(ActionCall): return ActionCall()
                    if current_state.can_act(ActionCheck): return ActionCheck()
            
            # STANDARD: Raise for value
            if current_state.can_act(ActionRaise):
                min_r, max_r = current_state.raise_bounds
                raise_amt = min_r + int(pot * 0.5)
                return ActionRaise(min(raise_amt, max_r))
            if current_state.can_act(ActionCall): return ActionCall()
            if current_state.can_act(ActionCheck): return ActionCheck()
            
        elif rank_class == 7 and not playing_cautious: # Two Pair
            limit = pot * 0.3 if not is_maniac else pot * 2.0 # Call massive overbets from maniacs
            if current_state.cost_to_call <= limit:
                if current_state.can_act(ActionCall): return ActionCall()
                if current_state.can_act(ActionCheck): return ActionCheck()
            
            if current_state.can_act(ActionCheck): return ActionCheck()
            return ActionFold()
            
        elif rank_class == 8 and not playing_cautious: # One Pair
            # HERO CALL: If they are a maniac, any pair is good enough to call down their bluffs
            if is_maniac and current_state.cost_to_call <= pot * 1.0:
                if current_state.can_act(ActionCall): return ActionCall()
                
            # Standard One Pair logic
            if current_state.cost_to_call == 0:
                if current_state.can_act(ActionCheck): return ActionCheck()
            elif current_state.cost_to_call <= pot * 0.1:
                if current_state.can_act(ActionCall): return ActionCall()
            
            if current_state.can_act(ActionCheck): return ActionCheck()
            return ActionFold()
            
        else: # High Card / Miss
            if current_state.can_act(ActionCheck): return ActionCheck()
            return ActionFold()

if __name__ == '__main__':
    run_bot(Player(), parse_args())