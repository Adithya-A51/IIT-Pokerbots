from pkbot.actions import ActionFold, ActionCall, ActionCheck, ActionRaise, ActionBid
from pkbot.states import GameInfo, PokerState
from pkbot.base import BaseBot
from pkbot.runner import parse_args, run_bot
import random
from treys import Card, Evaluator

class Player(BaseBot):
    def __init__(self) -> None:
        self.evaluator = Evaluator()

    def on_hand_start(self, game_info: GameInfo, current_state: PokerState) -> None:
        pass

    def on_hand_end(self, game_info: GameInfo, current_state: PokerState) -> None:
        pass

    def _get_rank(self, card_str: str) -> int:
        '''Converts a card string (e.g., 'Ah') to a numerical rank.'''
        rank_char = card_str[0]
        if rank_char.isdigit(): return int(rank_char)
        return {'T': 10, 'J': 11, 'Q': 12, 'K': 13, 'A': 14}[rank_char]

    def _evaluate_preflop_probabilistic(self, my_cards: list[str]) -> float:
        '''Returns a probabilistic power score for pre-flop hole cards.'''
        rank1 = self._get_rank(my_cards[0])
        rank2 = self._get_rank(my_cards[1])
        suit1 = my_cards[0][1]
        suit2 = my_cards[1][1]

        score = rank1 + rank2

        # Pocket pairs have the highest win equity pre-flop in Head-Up
        if rank1 == rank2:
            if rank1 >= 10: score += 14
            elif rank1 >= 7: score += 8
            else: score += 3
        else:
            # Suited cards increase flush probability (~2.5% equity bump)
            if suit1 == suit2: score += 4
            # Connected cards increase straight probability
            gap = abs(rank1 - rank2)
            if gap == 1: score += 2
            elif gap == 2: score += 1
            elif gap >= 3: score -= (gap - 2)

        # Normalize to an equity approximation (Max score ~42 for AA)
        # This turns the score into a rough percentile for decision making
        return score / 42.0

    def get_move(self, game_info: GameInfo, current_state: PokerState):
        my_cards = current_state.my_hand
        board = current_state.board
        street = current_state.street
        pot = current_state.pot
        is_bb = current_state.is_bb

        # --- PRE-FLOP LOGIC ---
        if street == 'pre-flop':
            equity = self._evaluate_preflop_probabilistic(my_cards)

            # Big Blind acts first post-flop, but Small Blind acts first pre-flop.

            # Premium hands (> 70% equity): Raise aggressively to build the pot
            if equity > 0.70:
                if current_state.can_act(ActionRaise):
                    min_r, max_r = current_state.raise_bounds
                    # Raise to roughly 3x the Big Blind (or the current pot size)
                    target = pot + 100
                    return ActionRaise(min(max(min_r + 200, target), max_r))
                if current_state.can_act(ActionCall): return ActionCall()

            # Playable hands (> 40% equity): Call reasonable bets
            elif equity > 0.40:
                if current_state.cost_to_call <= 80:
                    if current_state.can_act(ActionCall): return ActionCall()
                if current_state.can_act(ActionCheck): return ActionCheck()
            
            elif equity > 0.30:
                if current_state.cost_to_call <= 40:
                    if current_state.can_act(ActionCall): return ActionCall()
                if current_state.can_act(ActionCheck): return ActionCheck()
            

            # Trash hands: Fold unless free
            if current_state.can_act(ActionCheck): return ActionCheck()
            return ActionFold()

        # --- SNEAK PEEK AUCTION ---
        if street == 'auction':
            treys_hand = [Card.new(c) for c in my_cards]
            treys_board = [Card.new(c) for c in board]
            rank_val = self.evaluator.evaluate(treys_board, treys_hand)
            rank_class = self.evaluator.get_rank_class(rank_val)

            # If we have a very strong hand (Class 4 or lower: Flush+), we want them to bet into us.
            if rank_class <= 4:
                bid = min(2, current_state.my_chips)
            # If we missed entirely, don't spend chips.
            elif rank_class >= 8:
                bid = 0
            # If we have a marginal hand (Class 5-7: Pair/Two Pair), information helps us decide whether to fold or raise.
            else:
                bid = min(300, current_state.my_chips)
            return ActionBid(bid)

        # --- POST-FLOP LOGIC ---
        treys_hand = [Card.new(c) for c in my_cards]
        treys_board = [Card.new(c) for c in board]
        rank_val = self.evaluator.evaluate(treys_board, treys_hand)
        rank_class = self.evaluator.get_rank_class(rank_val) # 1 is best, 9 is worst

        # Map treys rank class back to rough equity (1.0 = perfect, 0.0 = terrible)
        # This is a heuristic mapping of rank class to win percentage
        post_flop_equity = (10 - rank_class) / 9.0

        # Adjust equity based on auction information
        if current_state.opp_revealed_cards:
            opp_rank = self._get_rank(current_state.opp_revealed_cards[0])
            # If they revealed an Ace/King and we have a weak pair or worse, reduce our perceived equity
            if opp_rank >= 13 and rank_class >= 8:
                post_flop_equity -= 0.2

        # Use Pot Odds to make mathematical calls
        # Pot odds = cost to call / (current pot + cost to call)
        pot_odds = current_state.cost_to_call / (pot + current_state.cost_to_call) if (pot + current_state.cost_to_call) > 0 else 0

        # Strong hand (Class 1-6: Trip+ or high Two Pair): Value bet / Raise
        if post_flop_equity >= 0.5:
            if current_state.can_act(ActionRaise):
                min_r, max_r = current_state.raise_bounds
                # Raise roughly half the pot
                target = current_state.opp_wager + int(pot * 0.5)
                return ActionRaise(min(max(min_r, target), max_r))
            if current_state.can_act(ActionCall): return ActionCall()

        # Marginal hand: Call if our equity is better than the pot odds
        elif post_flop_equity > pot_odds:
            if current_state.can_act(ActionCall): return ActionCall()
            if current_state.can_act(ActionCheck): return ActionCheck()

        # Weak hand / Bad odds: Check or Fold
        if current_state.can_act(ActionCheck): return ActionCheck()
        return ActionFold()

if __name__ == '__main__':
    run_bot(Player(), parse_args())