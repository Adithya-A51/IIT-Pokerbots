from pkbot.actions import ActionFold, ActionCall, ActionCheck, ActionRaise, ActionBid
from pkbot.states import GameInfo, PokerState
from pkbot.base import BaseBot
from pkbot.runner import parse_args, run_bot

from treys import Card, Evaluator, Deck
import itertools
import random


class Player(BaseBot):

    LEARNING_ROUNDS = 50

    def __init__(self):
        self.evaluator = Evaluator()
        self.round_count = 0

        # Bayesian model: P(strong | river raise)
        self.river_model = {
            "strong": 1,
            "weak": 1
        }

        self.opp_auction_bids = []

    # -------------------------
    # Round counter
    # -------------------------
    def on_hand_start(self, game_info, state):
        self.round_count += 1

    # -------------------------
    # Update Bayesian only when river raise shown
    # -------------------------
    def on_hand_end(self, game_info, state):

        if not hasattr(state, "showdown") or not state.showdown:
            return

        if state.street != "river":
            return

        board = getattr(state, "board", [])
        board_t = [Card.new(c) for c in board]

        for player, cards in state.showdown.items():
            if player == state.my_name:
                continue

            opp_hand = [Card.new(c) for c in cards]

            rank_class = self.evaluator.get_rank_class(
                self.evaluator.evaluate(board_t, opp_hand)
            )

            if rank_class <= 7:
                self.river_model["strong"] += 1
            else:
                self.river_model["weak"] += 1

    # -------------------------
    # Safe raise
    # -------------------------
    def safe_raise(self, state, strength=0.7):

        if not state.can_act(ActionRaise):
            return ActionCall() if state.can_act(ActionCall) else ActionCheck()

        min_r, max_r = state.raise_bounds
        amt = min_r + int((max_r - min_r) * strength)
        amt = max(min_r, min(amt, max_r))
        return ActionRaise(amt)

    # -------------------------
    # Exact river equity
    # -------------------------
    def river_equity(self, my_cards, board):

        known = my_cards + board
        known_t = [Card.new(c) for c in known]

        deck = Deck()
        for c in known_t:
            deck.cards.remove(c)

        my_hand = [Card.new(c) for c in my_cards]
        board_t = [Card.new(c) for c in board]

        wins = ties = total = 0

        for opp in itertools.combinations(deck.cards, 2):
            total += 1
            opp_hand = list(opp)

            my_score = self.evaluator.evaluate(board_t, my_hand)
            opp_score = self.evaluator.evaluate(board_t, opp_hand)

            if my_score < opp_score:
                wins += 1
            elif my_score == opp_score:
                ties += 1

        return (wins + 0.5 * ties) / total

    # -------------------------
    # Standard Monte Carlo
    # -------------------------
    def monte_carlo_equity(self, my_cards, board, sims=180):

        known = my_cards + board
        known_t = [Card.new(c) for c in known]

        wins = ties = 0

        for _ in range(sims):

            deck = Deck()
            for c in known_t:
                deck.cards.remove(c)

            deck.shuffle()

            opp = deck.draw(2)

            sim_board = [Card.new(c) for c in board]
            remaining = 5 - len(sim_board)
            if remaining > 0:
                sim_board += deck.draw(remaining)

            my_hand = [Card.new(c) for c in my_cards]

            my_score = self.evaluator.evaluate(sim_board, my_hand)
            opp_score = self.evaluator.evaluate(sim_board, opp)

            if my_score < opp_score:
                wins += 1
            elif my_score == opp_score:
                ties += 1

        return (wins + 0.5 * ties) / sims

    # -------------------------
    # Weighted river equity without rejection bias
    # -------------------------
    def bayesian_river_equity(self, my_cards, board):

        strong = self.river_model["strong"]
        weak = self.river_model["weak"]
        total_weight = strong + weak

        P_strong = strong / total_weight

        known = my_cards + board
        known_t = [Card.new(c) for c in known]

        deck = Deck()
        for c in known_t:
            deck.cards.remove(c)

        my_hand = [Card.new(c) for c in my_cards]
        board_t = [Card.new(c) for c in board]

        weighted_wins = weighted_total = 0

        for opp in itertools.combinations(deck.cards, 2):

            opp_hand = list(opp)
            rank_class = self.evaluator.get_rank_class(
                self.evaluator.evaluate(board_t, opp_hand)
            )

            if rank_class <= 7:
                weight = P_strong
            else:
                weight = 1 - P_strong

            my_score = self.evaluator.evaluate(board_t, my_hand)
            opp_score = self.evaluator.evaluate(board_t, opp_hand)

            if my_score < opp_score:
                weighted_wins += weight
            elif my_score == opp_score:
                weighted_wins += 0.5 * weight

            weighted_total += weight

        return weighted_wins / weighted_total

    # -------------------------
    # Main logic
    # -------------------------
    def get_move(self, game_info, state):

        my_cards = state.my_hand
        board = getattr(state, "board", [])

        # ---------------- Auction (Adaptive & Competitive) ----------------
        if state.street == "auction":

            equity = self.monte_carlo_equity(my_cards, [], sims=120)

            # Track opponent bids
            if hasattr(state, "last_actions"):
                for action in state.last_actions:
                    if action and "bid" in str(action).lower():
                        try:
                            amt = int(str(action).split("(")[1].split(")")[0])
                            self.opp_auction_bids.append(amt)
                        except:
                            pass

            avg_opp_bid = (
                sum(self.opp_auction_bids) / len(self.opp_auction_bids)
                if self.opp_auction_bids else 100
            )

            if equity < 0.55:
                return ActionBid(0)

            bid = int(equity * 300)
            bid = max(bid, int(avg_opp_bid + 10))

            return ActionBid(bid)

        # ---------------- Equity ----------------
        if len(board) == 5:
            if self.round_count > self.LEARNING_ROUNDS:
                equity = self.bayesian_river_equity(my_cards, board)
            else:
                equity = self.river_equity(my_cards, board)
        else:
            equity = self.monte_carlo_equity(my_cards, board, sims=180)

        min_r, max_r = state.raise_bounds if hasattr(state, "raise_bounds") else (0, 0)
        pot = state.pot
        call_cost = min_r

        pot_odds = call_cost / (pot + call_cost) if pot + call_cost > 0 else 0

        EV_call = equity * (pot + call_cost) - (1 - equity) * call_cost

        # Less passive raising threshold
        if equity > pot_odds + 0.15:
            return self.safe_raise(state, 0.75)

        if EV_call > 0:
            return ActionCall()

        if state.can_act(ActionCheck):
            return ActionCheck()

        return ActionFold()


if __name__ == "__main__":
    run_bot(Player(), parse_args())