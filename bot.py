'''
Sneak Peek Hold'em Bot - Tight Aggressive Strategy
'''
from pkbot.actions import ActionFold, ActionCall, ActionCheck, ActionRaise, ActionBid
from pkbot.states import GameInfo, PokerState
from pkbot.base import BaseBot
from pkbot.runner import parse_args, run_bot

class Player(BaseBot):
    def __init__(self) -> None:
        # Standard card values for fast evaluation
        self.rank_values = {'2': 2, '3': 3, '4': 4, '5': 5, '6': 6, '7': 7, 
                            '8': 8, '9': 9, 'T': 10, 'J': 11, 'Q': 12, 'K': 13, 'A': 14}

    def evaluate_hole_cards(self, my_cards):
        '''
        A fast O(1) heuristic to score the starting hand.
        Higher score = better hand.
        '''
        card1, card2 = my_cards[0], my_cards[1]
        rank1, rank2 = self.rank_values[card1[0]], self.rank_values[card2[0]]
        suit1, suit2 = card1[1], card2[1]

        score = max(rank1, rank2)
        
        # Bonus for pairs
        if rank1 == rank2:
            score += 10
        # Bonus for suited cards (flush potential)
        if suit1 == suit2:
            score += 2
        # Bonus for connected cards (straight potential)
        if abs(rank1 - rank2) <= 2:
            score += 1

        return score

    def on_hand_start(self, game_info: GameInfo, current_state: PokerState) -> None:
        pass

    def on_hand_end(self, game_info: GameInfo, current_state: PokerState) -> None:
        pass

    def get_move(self, game_info: GameInfo, current_state: PokerState) -> ActionFold | ActionCall | ActionCheck | ActionRaise | ActionBid:
        
        my_cards = current_state.my_hand
        hand_score = self.evaluate_hole_cards(my_cards)
        
        # 1. THE AUCTION PHASE
        if current_state.street == 'auction':
            # Only bid if our hand is reasonably strong (Score 12+ is roughly Q-high or better)
            if hand_score >= 12:
                # Bid 1 to 2 Big Blinds (20 to 40 chips)
                return ActionBid(30)
            else:
                return ActionBid(0)

        # 2. OPPONENT CARD LOGIC (If we won the auction or tied)
        danger_level = 0
        if current_state.opp_revealed_cards:
            for card in current_state.opp_revealed_cards:
                opp_rank = self.rank_values[card[0]]
                if opp_rank >= 11: # Jack, Queen, King, or Ace
                    danger_level += 1

        # 3. BETTING PHASES
        # If we see the opponent has a high card and we just have an average hand, fold to aggression
        if danger_level > 0 and hand_score < 14:
             if current_state.can_act(ActionFold):
                 # We don't want to call big bets if we are out-kicked
                 if current_state.can_act(ActionCheck):
                     return ActionCheck()
                 return ActionFold()

        # Standard Betting Logic based on hand strength
        if hand_score >= 18: # Premium hands (High pairs, AK suited)
            if current_state.can_act(ActionRaise):
                min_raise, max_raise = current_state.raise_bounds
                # Raise an aggressive but safe amount (e.g., min_raise + a few blinds)
                target_raise = min(max_raise, min_raise + 40)
                return ActionRaise(target_raise)
            return ActionCall()
            
        elif hand_score >= 12: # Playable hands
            if current_state.can_act(ActionCheck):
                return ActionCheck()
            return ActionCall()
            
        else: # Weak hands (Junk)
            if current_state.street == 'pre-flop':
                if current_state.can_act(ActionCheck):
                    return ActionCheck() # Free to stay in
                return ActionFold() # Don't pay to see the flop with junk
            
            # Post-flop: Fold to any aggression if our hand is still junk
            if current_state.can_act(ActionCheck):
                return ActionCheck()
            return ActionFold()
