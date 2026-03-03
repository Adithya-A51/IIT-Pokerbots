from pkbot.actions import ActionFold, ActionCall, ActionCheck, ActionRaise, ActionBid
from pkbot.states import GameInfo, PokerState
from pkbot.base import BaseBot
from pkbot.runner import parse_args, run_bot
import random
from treys import Card, Evaluator


class Player(BaseBot):
    def __init__(self) -> None:
        self.evaluator = Evaluator()
        self.cached_board = None
        self.cached_rank_class = None

    # ------------------------------------------------------------
    # Hand lifecycle hooks
    # ------------------------------------------------------------
    def on_hand_start(self, game_info: GameInfo, current_state: PokerState) -> None:
        pass

    def on_hand_end(self, game_info: GameInfo, current_state: PokerState) -> None:
        pass

    # ------------------------------------------------------------
    # Utility functions
    # ------------------------------------------------------------
    def _get_rank(self, card_str: str) -> int:
        rank_char = card_str[0]
        if rank_char.isdigit():
            return int(rank_char)
        return {'T': 10, 'J': 11, 'Q': 12, 'K': 13, 'A': 14}[rank_char]

    def _evaluate_preflop_probabilistic(self, my_cards: list[str]) -> float:
        rank1 = self._get_rank(my_cards[0])
        rank2 = self._get_rank(my_cards[1])
        suit1 = my_cards[0][1]
        suit2 = my_cards[1][1]

        score = rank1 + rank2

        if rank1 == rank2:
            if rank1 >= 10:
                score += 16
            elif rank1 >= 7:
                score += 10
            else:
                score += 5
        else:
            if suit1 == suit2:
                score += 4

            gap = abs(rank1 - rank2)
            if gap == 1:
                score += 3
            elif gap == 2:
                score += 0
            elif gap >= 4:
                score -= (gap - 2)

        return min(1.0, score / 42.0)

    def _postflop_equity_from_rank(self, rank_class: int) -> float:
        # 1 = best, 9 = worst
        if rank_class <= 2:
            return 0.95
        elif rank_class == 3:
            return 0.88
        elif rank_class == 4:
            return 0.80
        elif rank_class == 5:
            return 0.72
        elif rank_class == 6:
            return 0.65
        elif rank_class == 7:
            return 0.58
        elif rank_class == 8:
            return 0.50
        else:
            return 0.35

    # ------------------------------------------------------------
    # Main Decision Logic
    # ------------------------------------------------------------
    def get_move(self, game_info: GameInfo, current_state: PokerState):

        my_cards = current_state.my_hand
        board = current_state.board
        street = current_state.street
        pot = current_state.pot

        # ============================================================
        # PRE-FLOP
        # ============================================================
        if street == 'pre-flop':

            equity = self._evaluate_preflop_probabilistic(my_cards)

            if equity > 0.75:
                if current_state.can_act(ActionRaise):
                    min_r, max_r = current_state.raise_bounds
                    target = pot + 3 * 20
                    raise_amt = min(max(min_r, target), max_r)
                    return ActionRaise(raise_amt)
                if current_state.can_act(ActionCall):
                    return ActionCall()

            elif equity > 0.45:
                if current_state.cost_to_call <= pot * 0.4:
                    if current_state.can_act(ActionCall):
                        return ActionCall()
                if current_state.can_act(ActionCheck):
                    return ActionCheck()

            else:
                if current_state.can_act(ActionCheck):
                    return ActionCheck()
                return ActionFold()

        # ============================================================
        # AUCTION (FAST + AGGRESSIVE)
        # ============================================================
        if street == 'auction':

            if board != self.cached_board:
                treys_hand = [Card.new(c) for c in my_cards]
                treys_board = [Card.new(c) for c in board]
                rank = self.evaluator.evaluate(treys_board, treys_hand)
                self.cached_rank_class = self.evaluator.get_rank_class(rank)
                self.cached_board = board

            rank_class = self.cached_rank_class

            # Simple fast equity approximation
            equity = (10 - rank_class) / 9

            # Pot scaled aggressive bidding
            bid = int(pot * 0.22)

            # Strong hands deny info
            if equity > 0.8:
                bid = int(pot * 0.18)

            # Weak hands small pressure bid
            if equity < 0.45:
                bid = int(pot * 0.12)

            # Stack cap
            bid = min(bid, int(current_state.my_chips * 0.35))

            return ActionBid(max(0, bid))

       # ============================================================
        # POST-FLOP (FAST VERSION)
        # ============================================================

        if board != self.cached_board:
            treys_hand = [Card.new(c) for c in my_cards]
            treys_board = [Card.new(c) for c in board]
            rank = self.evaluator.evaluate(treys_board, treys_hand)
            self.cached_rank_class = self.evaluator.get_rank_class(rank)
            self.cached_board = board

        rank_class = self.cached_rank_class
        equity = (10 - rank_class) / 9

        pot_odds = 0
        if pot + current_state.cost_to_call > 0:
            pot_odds = current_state.cost_to_call / (pot + current_state.cost_to_call)

        # Strong
        if equity > 0.7:
            if current_state.can_act(ActionRaise):
                min_r, max_r = current_state.raise_bounds
                target = current_state.opp_wager + int(pot * 0.6)
                return ActionRaise(min(max(min_r, target), max_r))
            if current_state.can_act(ActionCall):
                return ActionCall()

        # Medium
        if equity > pot_odds:
            if current_state.can_act(ActionCall):
                return ActionCall()
            if current_state.can_act(ActionCheck):
                return ActionCheck()

        # Weak
        if current_state.can_act(ActionCheck):
            return ActionCheck()

        return ActionFold()


if __name__ == '__main__':
    run_bot(Player(), parse_args())