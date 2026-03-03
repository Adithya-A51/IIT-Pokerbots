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
        # ... (Keep the exact same pre-flop O(1) evaluator from previous code) ...
        card1, card2 = my_cards[0], my_cards[1]
        rank1, rank2 = self.rank_values[card1[0]], self.rank_values[card2[0]]
        suit1, suit2 = card1[1], card2[1]
        score = max(rank1, rank2)
        if rank1 == rank2: score += 10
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
        
        # 1. THE AUCTION PHASE
        if current_state.street == 'auction':
            if hand_score > 18:
                return ActionBid(300)
            if hand_score >= 12:
                return ActionBid(100)
            return ActionBid(0)

        # 2. PRE-FLOP PLAY
        if current_state.street == 'pre-flop':
            if hand_score >= 18: 
                if current_state.can_act(ActionRaise):
                    min_raise, max_raise = current_state.raise_bounds
                    return ActionRaise(min(max_raise, min_raise + 100))
                return ActionCall()
            elif hand_score >= 12:
                if current_state.can_act(ActionCheck): return ActionCheck()
                return ActionCall()
            else:
                if current_state.can_act(ActionCheck): return ActionCheck()
                return ActionFold()

        # ---------------------------------------------------------
        # 3. POST-FLOP PLAY (Flop, Turn, River) using Treys
        # ---------------------------------------------------------
        
        # Note: Replace 'board_cards' if your engine uses a different variable name for community cards
        board_cards = getattr(current_state, 'board', []) 
        
        if board_cards:
            # Convert string cards ('Ah') to Treys integer format
            my_treys_hand = [Card.new(c) for c in my_cards]
            board_treys = [Card.new(c) for c in board_cards]
            
            # Evaluate the hand
            score = self.evaluator.evaluate(board_treys, my_treys_hand)
            hand_class = self.evaluator.get_rank_class(score)
            
            # hand_class breakdown:
            # 1: Straight Flush, 2: Four of a Kind, 3: Full House
            # 4: Flush, 5: Straight, 6: Three of a Kind
            # 7: Two Pair, 8: One Pair, 9: High Card
            
            # Determine Risk based on the minimum raise required to stay in
            # If the min_raise is unusually high, the opponent is betting big.
            min_raise, max_raise = current_state.raise_bounds if hasattr(current_state, 'raise_bounds') else (0, 0)
            high_risk_bet = min_raise > 100 
            
            # The "Double Jack" Defense: 
            # If the opponent bets heavily and we only have One Pair (8) or High Card (9), FOLD.
            if high_risk_bet and hand_class >= 8:
                if current_state.can_act(ActionFold):
                    return ActionFold()
                return ActionCheck()
                
            # Aggressive Play: We have Two Pair (7) or better
            if hand_class <= 7:
                if current_state.can_act(ActionRaise):
                    # We have a strong hand, raise them back!
                    target_raise = min(max_raise, min_raise + 50)
                    return ActionRaise(target_raise)
                return ActionCall()
                
            # Default safe play for marginal situations
            if current_state.can_act(ActionCheck):
                return ActionCheck()
            return ActionCall()

        # Fallback if board_cards somehow isn't populated
        if current_state.can_act(ActionCheck):
            return ActionCheck()
        return ActionFold()
    
if __name__ == '__main__':
    run_bot(Player(), parse_args())