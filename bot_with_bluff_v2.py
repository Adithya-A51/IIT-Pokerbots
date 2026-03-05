from pkbot.actions import ActionFold, ActionCall, ActionCheck, ActionRaise, ActionBid
from pkbot.states import GameInfo, PokerState
from pkbot.base import BaseBot
from pkbot.runner import parse_args, run_bot

import random
from treys import Card, Evaluator

class Player(BaseBot):
    def __init__(self) -> None:
        self.evaluator = Evaluator()
        
        # --- Memory Variables ---
        self.opp_aggressions = 0
        self.opp_opportunities = 0
        self.maniac_index = 0.0
        
        # --- Current Hand State ---
        self.is_bluffing_hand = False
        self.last_street = None
        self.street_opportunity_logged = False

    def on_hand_start(self, game_info: GameInfo, current_state: PokerState) -> None:
        # 10% chance to run a calculated bluff
        self.is_bluffing_hand = random.random() < 0.05
        
        self.last_street = None
        self.street_opportunity_logged = False

    def on_hand_end(self, game_info: GameInfo, current_state: PokerState) -> None:
        if self.opp_opportunities > 0:
            self.maniac_index = self.opp_aggressions / self.opp_opportunities
            
        # Decay the history slightly (rolling average) 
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

    def _is_river_vulnerable(self, my_cards_str: list[str], board_str: list[str], rank_class: int) -> bool:
        '''
        O(1) Heuristic check for river vulnerabilities to prevent timeouts.
        Replaces the slow O(N^2) loop while still detecting mutual flushes and straights.
        '''
        board_suits = [c[1] for c in board_str]
        board_ranks = [self._get_rank(c) for c in board_str]
        my_ranks = [self._get_rank(c) for c in my_cards_str]
        
        # 1. Count board suits and ranks
        suit_counts = {s: board_suits.count(s) for s in set(board_suits)}
        max_suit_count = max(suit_counts.values()) if suit_counts else 0
        board_is_paired = any(board_ranks.count(r) >= 2 for r in set(board_ranks))
        
        # 2. Flush Vulnerability
        if rank_class == 4: 
            if board_is_paired:
                return True # Vulnerable to a Full House
                
            flush_suit = None
            for s, count in suit_counts.items():
                if count >= 3: flush_suit = s
                
            if flush_suit:
                my_flush_ranks = [self._get_rank(c) for c in my_cards_str if c[1] == flush_suit]
                if my_flush_ranks:
                    my_highest = max(my_flush_ranks)
                    # If we don't hold the Ace (14) or King (13) of the flush suit, we are vulnerable
                    if my_highest < 13: 
                        return True

        # 3. Straight Vulnerability
        elif rank_class == 5: 
            if board_is_paired:
                return True # Vulnerable to a Full House
            if max_suit_count >= 3:
                return True # Vulnerable to a Flush
                
            # Dummy end of straight check
            if max(my_ranks) < max(board_ranks) - 1:
                return True

        # 4. Trips / Two Pair Vulnerability
        elif rank_class in [6, 7]: 
            if max_suit_count >= 3:
                return True # Heavy Flush threat
                
            unique_board_ranks = sorted(list(set(board_ranks)))
            for i in range(len(unique_board_ranks) - 2):
                if unique_board_ranks[i+2] - unique_board_ranks[i] <= 4:
                    return True # Straight threat is present

        return False

    def get_move(self, game_info: GameInfo, current_state: PokerState):
        my_cards_str = current_state.my_hand
        board_str = current_state.board
        street = current_state.street
        pot = current_state.pot
        
        is_maniac = (self.maniac_index > 0.5) and (game_info.round_num > 10)
        
        # --- ACCURATE AGGRESSION TRACKING ---
        if street not in ['pre-flop', 'auction']:
            if street != self.last_street:
                self.last_street = street
                self.street_opportunity_logged = False
            
            if not self.street_opportunity_logged:
                self.opp_opportunities += 1
                if current_state.cost_to_call > (pot * 0.5):
                    self.opp_aggressions += 1
                self.street_opportunity_logged = True

        # --- THE BLUFF ABORT SWITCH ---
        if self.is_bluffing_hand and current_state.cost_to_call > (pot * 0.3):
            self.is_bluffing_hand = False

        # ==========================================
        # PRE-FLOP STRATEGY
        # ==========================================
        if street == 'pre-flop':
            tier = self._evaluate_preflop(my_cards_str)
            
            # Disguise our hand as Tier 2 if we are bluffing
            if self.is_bluffing_hand and not is_maniac:
                tier = 2 

            if tier == 1:
                if current_state.can_act(ActionRaise):
                    min_r, max_r = current_state.raise_bounds
                    return ActionRaise(min(min_r + 200, max_r))
                if current_state.can_act(ActionCall): return ActionCall()
                return ActionCheck()
                
            elif tier <= 3:
                if current_state.cost_to_call <= 80:
                    if current_state.can_act(ActionCall): return ActionCall()
                    if current_state.can_act(ActionCheck): return ActionCheck()
                    
            elif tier == 4:
                if current_state.cost_to_call <= 40:
                    if current_state.can_act(ActionCall): return ActionCall()
                    if current_state.can_act(ActionCheck): return ActionCheck()
            
            if current_state.can_act(ActionCheck): return ActionCheck()
            return ActionFold()

        # --- Convert cards for Treys ---
        treys_hand = [Card.new(c) for c in my_cards_str]
        treys_board = [Card.new(c) for c in board_str]
        hand_rank = self.evaluator.evaluate(treys_board, treys_hand)
        rank_class = self.evaluator.get_rank_class(hand_rank)

        # ==========================================
        # SNEAK PEEK AUCTION STRATEGY
        # ==========================================
        if street == 'auction':
            tier = self._evaluate_preflop(my_cards_str)
            
            # If bluffing, bid high to fake a drawing/strong hand
            if self.is_bluffing_hand:
                return ActionBid(min(150, current_state.my_chips))
                
            if rank_class <= 4:
                bid_amt = min(2, current_state.my_chips)
            elif rank_class == 9:
                bid_amt = 0 
            else:
                if is_maniac and tier <= 3:
                    bid_amt = min(150, current_state.my_chips)
                else:
                    bid_amt = min(int(pot * 0.15), current_state.my_chips)
                
            return ActionBid(bid_amt)

        # ==========================================
        # POST-FLOP CONNECTION CHECK
        # ==========================================
        is_playing_board = False
        
        my_ranks = [self._get_rank(c) for c in my_cards_str]
        board_ranks = [self._get_rank(c) for c in board_str]
        hole_cards_connect = (my_ranks[0] == my_ranks[1]) or (my_ranks[0] in board_ranks) or (my_ranks[1] in board_ranks)

        # 1. Kicker Illusion Check
        if rank_class in [6, 7, 8] and not hole_cards_connect:
            is_playing_board = True
            
        # 2. Counterfeit Flushes and Straights Check
        if len(board_str) == 5 and not is_playing_board:
            board_val = self.evaluator.evaluate(treys_board[:2], treys_board[2:])
            if hand_rank >= board_val: 
                is_playing_board = True
                
        if is_playing_board:
            rank_class = 9  

        # --- Cautious Play against Revealed Threats ---
        playing_cautious = False
        if current_state.opp_revealed_cards:
            opp_card = current_state.opp_revealed_cards[0]
            if self._get_rank(opp_card) >= 13 and rank_class >= 8:
                playing_cautious = True

        # --- APPLY BLUFF MODIFIER ---
        if self.is_bluffing_hand and not is_maniac:
            rank_class = min(rank_class, 7) # Fake a Two Pair

        # ==========================================
        # RIVER HEURISTIC EQUITY CHECK
        # ==========================================
        vulnerable_river = False
        if street == 'river' and rank_class <= 6:
            vulnerable_river = self._is_river_vulnerable(my_cards_str, board_str, rank_class)
            
            # Factor in Sneak Peek data
            if current_state.opp_revealed_cards and not vulnerable_river:
                opp_rank = self._get_rank(current_state.opp_revealed_cards[0])
                opp_suit = current_state.opp_revealed_cards[0][1]
                board_suits = [c[1] for c in board_str]
                
                if board_suits.count(opp_suit) >= 3 and opp_rank >= 12:
                    vulnerable_river = True

        # ==========================================
        # POST-FLOP BETTING STRATEGY
        # ==========================================
        if rank_class <= 6:
            # Shift to Pot Control if the board texture threatens our monster
            if street == 'river' and vulnerable_river:
                if current_state.is_bb and current_state.cost_to_call == 0:
                    if current_state.can_act(ActionCheck): return ActionCheck()
                
                limit = pot * 0.8 if not is_maniac else pot * 2.0
                if current_state.cost_to_call <= limit:
                    if current_state.can_act(ActionCall): return ActionCall()
                    if current_state.can_act(ActionCheck): return ActionCheck()
                
                if current_state.can_act(ActionCheck): return ActionCheck()
                return ActionFold()

            else:
                if current_state.can_act(ActionRaise):
                    min_r, max_r = current_state.raise_bounds
                    raise_amt = min_r + int(pot * 0.6)
                    return ActionRaise(min(raise_amt, max_r))
                if current_state.can_act(ActionCall): return ActionCall()
                if current_state.can_act(ActionCheck): return ActionCheck()
            
        elif rank_class == 7 and not playing_cautious: 
            limit = pot * 0.4 if not is_maniac else pot * 2.0 
            if current_state.cost_to_call <= limit:
                if current_state.can_act(ActionCall): return ActionCall()
                if current_state.can_act(ActionCheck): return ActionCheck()
            
            if current_state.can_act(ActionCheck): return ActionCheck()
            return ActionFold()
            
        elif rank_class == 8 and not playing_cautious: 
            if is_maniac and current_state.cost_to_call <= pot * 1.5:
                if current_state.can_act(ActionCall): return ActionCall()
                
            if current_state.cost_to_call == 0:
                if current_state.can_act(ActionCheck): return ActionCheck()
            elif current_state.cost_to_call <= pot * 0.15:
                if current_state.can_act(ActionCall): return ActionCall()
            
            if current_state.can_act(ActionCheck): return ActionCheck()
            return ActionFold()
            
        else: # Miss
            if current_state.can_act(ActionCheck): return ActionCheck()
            return ActionFold()

if __name__ == '__main__':
    run_bot(Player(), parse_args())