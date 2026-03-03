
from pkbot.actions import ActionFold, ActionCall, ActionCheck, ActionRaise, ActionBid
from pkbot.states import GameInfo, PokerState
from pkbot.base import BaseBot
from pkbot.runner import parse_args, run_bot

import random
from treys import Card, Evaluator

class Player(BaseBot):
    def __init__(self) -> None:
        # Initialize the treys evaluator once to save time
        self.evaluator = Evaluator()

    def on_hand_start(self, game_info: GameInfo, current_state: PokerState) -> None:
        pass

    def on_hand_end(self, game_info: GameInfo, current_state: PokerState) -> None:
        pass

    def _get_rank(self, card_str: str) -> int:
        '''Converts a card string (e.g., 'Ah', 'Td') into a numerical rank for pre-flop.'''
        rank_char = card_str[0]
        if rank_char.isdigit():
            return int(rank_char)
        return {'T': 10, 'J': 11, 'Q': 12, 'K': 13, 'A': 14}[rank_char]

    def _evaluate_preflop(self, my_cards: list[str]) -> int:
        
        card1, card2 = my_cards[0], my_cards[1]
        
        # Extract ranks and suits
        rank1 = self._get_rank(card1)
        rank2 = self._get_rank(card2)
        suit1 = card1[1]
        suit2 = card2[1]
        
        # 1. Base Score: Sum of the two card ranks (Max 28 for AA)
        score = rank1 + rank2
        if rank1 == rank2:
            # High pairs (TT-AA) are premium heads-up hands.
            if rank1 >= 10:
                score += 14
            # Medium pairs (77-99) are strong but vulnerable.
            elif rank1 >= 7:
                score += 8
            # Low pairs (22-66) are strictly for set-mining. Severely penalized.
            else:
                score += 3
        else:
            # 3. Suited Bonus: Only applies if cards are not paired (~2.5% equity bump)
            if suit1 == suit2:
                score += 4
                
            # 4. Connector / Gap adjustment for straight probability
            gap = abs(rank1 - rank2)
            if gap == 1:
                score += 1   # Connectors (e.g., J T) get a slight bump
            elif gap == 2:
                score += 0   # One-gappers (e.g., J 9) are neutral
            elif gap >= 3:
                score -= (gap - 2) # Penalize disconnected cards (e.g., A 2 gets -10)
                
        # 5. Map the mathematical score to our 4 Tiers
        # Examples of new pair scores:
        # AA = 14+14+14 = 42 (Tier 1)
        # 88 = 8+8+8 = 24 (Tier 2)
        # 55 = 5+5+3 = 13 (Tier 4)
        # 22 = 2+2+3 = 7 (Tier 4)
        
        if score >= 30:
            return 1 # Premium (e.g., AA, AKs, TT)
        elif score >= 24:
            return 2 # Strong (e.g., 88, KQs, JTs)
        elif score >= 18:
            return 3 # Playable (e.g., A8o, 77, 97s)
        elif score >= 13:
            return 4 # Trash (e.g., 22-66, 72o, J4o))    
        else:
            return 5                             

    def get_move(self, game_info: GameInfo, current_state: PokerState):
        my_cards_str = current_state.my_hand
        board_str = current_state.board
        street = current_state.street
        pot = current_state.pot
        
        # --- 1. Pre-Flop Betting Strategy ---
        # --- 1. Pre-Flop Betting Strategy ---
        if street == 'pre-flop':
            tier = self._evaluate_preflop(my_cards_str)
            
            if tier == 1:
                # Premium hand: Try to raise
                if current_state.can_act(ActionRaise):
                    min_r, max_r = current_state.raise_bounds
                    # Standard 2.5x raise
                    return ActionRaise(min(min_r + 200, max_r))
                # If we can't raise, call. If we can't call (cost is 0), check.
                if current_state.can_act(ActionCall):
                    return ActionCall()
                return ActionCheck()
                
            elif tier <= 3:
                # Playable hand: Call if the cost to call is reasonable (<= 40)
                if current_state.cost_to_call <= 80:
                    if current_state.can_act(ActionCall):
                        return ActionCall()
                    if current_state.can_act(ActionCheck):
                        return ActionCheck()
                    
            elif tier <= 4:
                # Playable hand: Call if the cost to call is reasonable (<= 40)
                if current_state.cost_to_call <= 40:
                    if current_state.can_act(ActionCall):
                        return ActionCall()
                    if current_state.can_act(ActionCheck):
                        return ActionCheck()
            
            # Trash hand or bet is too expensive: Check if it's free, otherwise fold
            if current_state.can_act(ActionCheck):
                return ActionCheck()
            return ActionFold()

        # --- Convert cards for Treys (Post-Flop onwards) ---
        treys_hand = [Card.new(c) for c in my_cards_str]
        treys_board = [Card.new(c) for c in board_str]
        
        # Rank is 1 (Royal Flush) to 7462 (Worst hand). Lower is better.
        hand_rank = self.evaluator.evaluate(treys_board, treys_hand)
        # Class is 1 (Straight Flush) to 9 (High Card).
        rank_class = self.evaluator.get_rank_class(hand_rank)

        # --- 2. Sneak Peek Auction Strategy ---
        # Occurs after the flop is dealt [cite: 10]
        if street == 'auction':
            if rank_class <= 4:
                # Strong hand (Flush, Straight, Three of a Kind+). We want action, don't need info.
                bid_amt = min(2, current_state.my_chips)
            elif rank_class == 9:
                # Trash hand (High Card). Don't waste chips in a second-price auction[cite: 11].
                bid_amt = 0
            else:
                # Marginal hand (Pair, Two Pair). Information is highly valuable to see where we stand.
                bid_amt = min(300, current_state.my_chips)
                
            return ActionBid(bid_amt)

        # --- 3. Post-Flop Betting Strategy (Flop, Turn, River) ---
        
        # --- 3. Post-Flop Betting Strategy (Flop, Turn, River) ---
        
        playing_cautious = False
        if current_state.opp_revealed_cards:
            opp_card = current_state.opp_revealed_cards[0]
            # Play cautious if they revealed a King/Ace and we only have a pair or worse
            if self._get_rank(opp_card) >= 13 and rank_class >= 8:
                playing_cautious = True
        
        # Class 6 or lower includes: Three of a Kind, Straight, Flush, Full House, Quads, Straight Flush
        if rank_class <= 6:
            # Monster Hand: We want to build the pot
            if current_state.can_act(ActionRaise):
                min_r, max_r = current_state.raise_bounds
                raise_amt = min_r + int(pot * 0.5)
                return ActionRaise(min(raise_amt, max_r))
            
            # Fallbacks if raising is not legally allowed
            if current_state.can_act(ActionCall):
                return ActionCall()
            if current_state.can_act(ActionCheck):
                return ActionCheck()
            
        elif rank_class == 7 and not playing_cautious:
            # Good Hand (Two Pair): Call if cheap, otherwise check
            if current_state.cost_to_call <= pot * 0.3:
                if current_state.can_act(ActionCall):
                    return ActionCall()
                if current_state.can_act(ActionCheck):
                    return ActionCheck()
            
            if current_state.can_act(ActionCheck):
                return ActionCheck()
            return ActionFold()
            
        elif rank_class == 8 and not playing_cautious:
            # Weak Hand (One Pair): Only call if very cheap
            if current_state.cost_to_call == 0:
                if current_state.can_act(ActionCheck):
                    return ActionCheck()
            elif current_state.cost_to_call <= pot * 0.1:
                if current_state.can_act(ActionCall):
                    return ActionCall()
            
            if current_state.can_act(ActionCheck):
                return ActionCheck()
            return ActionFold()
            
        else:
            # Complete Miss (High Card) or playing scared
            if current_state.can_act(ActionCheck):
                return ActionCheck()
            return ActionFold()

if __name__ == '__main__':
    run_bot(Player(), parse_args())