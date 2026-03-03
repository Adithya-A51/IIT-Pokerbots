from pkbot.actions import ActionFold, ActionCall, ActionCheck, ActionRaise, ActionBid
from pkbot.states import GameInfo, PokerState
from pkbot.base import BaseBot
from pkbot.runner import parse_args, run_bot

# Import treys
from treys import Card, Evaluator

class Player(BaseBot):
    def __init__(self) -> None:
        self.rank_values = {'2': 2, '3': 3, '4': 4, '5': 5, '6': 6, '7': 7, 
                            '8': 8, '9': 9, 'T': 10, 'J': 11, 'Q': 12, 'K': 13, 'A': 14}
        
        # Initialize the treys evaluator once to save time
        self.evaluator = Evaluator()

    def evaluate_hole_cards(self, my_cards):
        card1, card2 = my_cards[0], my_cards[1]
        rank1, rank2 = self.rank_values[card1[0]], self.rank_values[card2[0]]
        suit1, suit2 = card1[1], card2[1]
        score = max(rank1, rank2)
        if rank1 == rank2: 
            if rank1 > 8:
                score += 10
            elif rank1 >= 6:
                score += 7
            else:
                score += 4
        if suit1 == suit2: score += 2
        if abs(rank1 - rank2) <= 2: score += 1
        return score

    def on_hand_start(self, game_info: GameInfo, current_state: PokerState) -> None:
        pass

    def on_hand_end(self, game_info: GameInfo, current_state: PokerState) -> None:
        pass

    def get_move(self, game_info: GameInfo, current_state: PokerState) -> ActionFold | ActionCall | ActionCheck | ActionRaise | ActionBid:
        
        my_cards = current_state.my_hand
        hand_score = self.evaluate_hole_cards(my_cards)
        
        # 1. THE AUCTION PHASE (Fixed Logic)
        if current_state.street == 'auction':
            max_bet = current_state.my_chips
            if hand_score >= 18:
                return ActionBid(min(500, max_bet))
            elif hand_score >= 10:
                return ActionBid(min(300, max_bet))
            return ActionBid(0)

        # 2. PRE-FLOP PLAY (Fixed Clamps)
        if current_state.street == 'pre-flop':
            if hand_score >= 16: 
                if current_state.can_act(ActionRaise):
                    min_raise, max_raise = current_state.raise_bounds
                    target_raise = min_raise + 100
                    safe_raise = max(min_raise, min(target_raise, max_raise))
                    return ActionRaise(safe_raise)
                return ActionCall()
            elif hand_score >= 10:
                if current_state.can_act(ActionCheck): return ActionCheck()
                return ActionCall()
            else:
                if current_state.can_act(ActionCheck): return ActionCheck()
                return ActionFold()

        # ---------------------------------------------------------
        # 3. POST-FLOP PLAY (Flop, Turn, River)
        # ---------------------------------------------------------

        board_cards = getattr(current_state, 'board_cards', []) 
        
        if board_cards:
            my_treys_hand = [Card.new(c) for c in my_cards]
            board_treys = [Card.new(c) for c in board_cards]

            my_ranks = [Card.get_rank_int(c) for c in my_treys_hand]
            board_ranks = sorted([Card.get_rank_int(c) for c in board_treys], reverse=True)
            board_suits = [Card.get_suit_int(c) for c in board_treys] 
            
            score = self.evaluator.evaluate(board_treys, my_treys_hand)
            hand_class = self.evaluator.get_rank_class(score)
            
            pair_rank = -1
            if my_ranks[0] == my_ranks[1]: pair_rank = my_ranks[0]
            elif my_ranks[0] in board_ranks: pair_rank = my_ranks[0]
            elif my_ranks[1] in board_ranks: pair_rank = my_ranks[1]

            second_highest_board_card = board_ranks[1] if len(board_ranks) > 1 else board_ranks[0]
            is_good_pair = (pair_rank >= second_highest_board_card)

            # --- RESTORED: OPPONENT HAND EVALUATION ---
            opp_danger_score = 0
            if current_state.opp_revealed_cards:
                opp_card_str = current_state.opp_revealed_cards[0]
                opp_trey = Card.new(opp_card_str)
                opp_rank = Card.get_rank_int(opp_trey)
                opp_suit = Card.get_suit_int(opp_trey)
                
                if opp_rank in board_ranks: opp_danger_score += 50 
                elif board_ranks and opp_rank > max(board_ranks): opp_danger_score += 20
                if board_suits.count(opp_suit) >= 2: opp_danger_score += 30 
            # ------------------------------------------

            min_raise, max_raise = current_state.raise_bounds if hasattr(current_state, 'raise_bounds') else (0, 0)
            high_risk_bet = min_raise > 400 
            
            # FOLD LOGIC (Now respects opponent data)
            if opp_danger_score >= 30 and hand_class >= 8 and not is_good_pair:
                if current_state.can_act(ActionCheck): return ActionCheck()
                return ActionFold()

            if hand_class == 9 and (high_risk_bet or opp_danger_score > 0):
                if current_state.can_act(ActionCheck): return ActionCheck()
                return ActionFold()
                
            if hand_class == 8 and not is_good_pair and high_risk_bet:
                if current_state.can_act(ActionCheck): return ActionCheck()
                return ActionFold()

            # AGGRESSIVE PLAY / VALUE BETTING (Fixed Clamps)
            if hand_class <= 7:
                if current_state.can_act(ActionRaise):
                    target_raise = min_raise + 300
                    safe_raise = max(min_raise, min(target_raise, max_raise))
                    return ActionRaise(safe_raise)
                return ActionCall()
                
            # SAFE CONTINUATION (Fixed Clamps)
            if pair_rank > second_highest_board_card:
                if current_state.can_act(ActionRaise):
                    target_raise = min_raise + 200
                    safe_raise = max(min_raise, min(target_raise, max_raise))
                    return ActionRaise(safe_raise)
                
            if current_state.can_act(ActionCheck):
                return ActionCheck()
            return ActionCall()

        if current_state.can_act(ActionCheck):
            return ActionCheck()
        return ActionFold()
            
    
if __name__ == '__main__':
    run_bot(Player(), parse_args())



