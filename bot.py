'''
Simple example pokerbot, written in Python.
'''
from pkbot.actions import ActionFold, ActionCall, ActionCheck, ActionRaise, ActionBid
from pkbot.states import GameInfo, PokerState
from pkbot.base import BaseBot
from pkbot.runner import parse_args, run_bot

import random


class Player(BaseBot):
    '''
    A pokerbot.
    '''

    def __init__(self) -> None:
        '''
        Called when a new game starts. Called exactly once.
        '''
        # Standard card values for fast O(1) evaluation to avoid the 20-second global timeout
        self.rank_values = {'2': 2, '3': 3, '4': 4, '5': 5, '6': 6, '7': 7, 
                            '8': 8, '9': 9, 'T': 10, 'J': 11, 'Q': 12, 'K': 13, 'A': 14}

    def evaluate_hole_cards(self, my_cards):
        '''
        A fast heuristic to score the starting hand.
        Higher score = better hand.
        '''
        card1, card2 = my_cards[0], my_cards[1]
        rank1, rank2 = self.rank_values[card1[0]], self.rank_values[card2[0]]
        suit1, suit2 = card1[1], card2[1]

        score = max(rank1, rank2)
        
        # Bonus for pairs
        if rank1 == rank2:
            score += 10
        # Bonus for suited cards
        if suit1 == suit2:
            score += 2
        # Bonus for connected cards
        if abs(rank1 - rank2) <= 2:
            score += 1

        return score

    def on_hand_start(self, game_info: GameInfo, current_state: PokerState) -> None:
        '''
        Called when a new round starts. Called NUM_ROUNDS times.
        '''
        my_bankroll = game_info.bankroll
        time_bank = game_info.time_bank
        round_num = game_info.round_num
        my_cards = current_state.my_hand
        opp_revealed_cards = current_state.opp_revealed_cards
        big_blind = current_state.is_bb
        pass

    def on_hand_end(self, game_info: GameInfo, current_state: PokerState) -> None:
        '''
        Called when a round ends. Called NUM_ROUNDS times.
        '''
        my_delta = current_state.payoff
        street = current_state.street
        my_cards = current_state.my_hand
        opp_revealed_cards = current_state.opp_revealed_cards

    def get_move(self, game_info: GameInfo, current_state: PokerState) -> ActionFold | ActionCall | ActionCheck | ActionRaise | ActionBid:
        '''
        Where the magic happens - your code should implement this function.
        '''
        my_cards = current_state.my_hand
        hand_score = self.evaluate_hole_cards(my_cards)

        # 1. THE AUCTION PHASE
        if current_state.street == 'auction':
            # Only bid if our hand is reasonably strong (Score 12+ is roughly Q-high or better)
            if hand_score >= 12:
                # Bid a small amount: 30 chips
                return ActionBid(30)
            else:
                return ActionBid(0)

        # 2. EVALUATING OPPONENT'S REVEALED CARD
        danger_level = 0
        if current_state.opp_revealed_cards:
            for card in current_state.opp_revealed_cards:
                opp_rank = self.rank_values[card[0]]
                if opp_rank >= 11: # Jack, Queen, King, or Ace
                    danger_level += 1

        # 3. BETTING PHASES
        # If we see the opponent has a high card and our hand is weak, fold to aggression
        if danger_level > 0 and hand_score < 14:
             if current_state.can_act(ActionFold):
                 if current_state.can_act(ActionCheck):
                     return ActionCheck()
                 return ActionFold()

        # Standard Betting Logic
        if hand_score >= 18: # Premium hands (High pairs, AK suited)
            if current_state.can_act(ActionRaise):
                min_raise, max_raise = current_state.raise_bounds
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
                    return ActionCheck()
                return ActionFold()
            
            if current_state.can_act(ActionCheck):
                return ActionCheck()
            return ActionFold()


if __name__ == '__main__':
    run_bot(Player(), parse_args())