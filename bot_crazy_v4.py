from pkbot.actions import ActionFold, ActionCall, ActionCheck, ActionRaise, ActionBid
from pkbot.states import GameInfo, PokerState
from pkbot.base import BaseBot
from pkbot.runner import parse_args, run_bot

from treys import Card, Evaluator
import random

class Player(BaseBot):
    def __init__(self) -> None:
        self.evaluator = Evaluator()

        # -------------------------------------------------------
        # TUNABLE BLUFF PARAMETERS  (set to 0 to disable)
        # -------------------------------------------------------
        # Frequency (0.0 – 1.0) with which we fire a bluff bet
        # on the river when we've completely missed.
        self.RIVER_BLUFF_FREQ      = 0.0   # pure bluff on total miss

        # Frequency with which we semi-bluff raise on the flop/turn
        # when we have a draw (rank_class 8/9 but hole cards connect
        # to a draw — handled in _has_draw()).
        self.SEMI_BLUFF_FREQ       = 0.0   # semi-bluff raise on draws

        # When bluffing, size as a fraction of the pot.
        self.BLUFF_BET_FRAC        = 0.75  # e.g. 0.75 = 75% pot bluff
        # -------------------------------------------------------

        # --- Opponent model ---
        self.opp_aggressions       = 0.0
        self.opp_opportunities     = 0.0
        self.maniac_index          = 0.0   # rolling aggression ratio

        # Per-street aggression (flop / turn / river)
        self.street_agg            = {'flop': 0.0, 'turn': 0.0, 'river': 0.0}
        self.street_opp            = {'flop': 0.0, 'turn': 0.0, 'river': 0.0}

        self.opp_fold_to_raise     = 0.0   # times opp folded after we raised
        self.opp_raise_opportunities = 0.0  # times we raised (opp had chance to fold)

        # --- Current hand state ---
        self.last_street           = None
        self.street_opportunity_logged = False
        self.last_action_was_raise = False   # did WE raise last action?

    # ================================================================
    # HAND LIFECYCLE
    # ================================================================

    def on_hand_start(self, game_info: GameInfo, current_state: PokerState) -> None:
        self.last_street                = None
        self.street_opportunity_logged  = False
        self.last_action_was_raise      = False

    def on_hand_end(self, game_info: GameInfo, current_state: PokerState) -> None:
        # Update global maniac index
        if self.opp_opportunities > 0:
            self.maniac_index = self.opp_aggressions / self.opp_opportunities

        # Update fold-to-raise rate
        if self.last_action_was_raise and current_state.is_terminal:
            self.opp_raise_opportunities += 1
            if current_state.payoff > 0:        # opp folded → we won uncontested
                self.opp_fold_to_raise += 1

        # Decay history (rolling average feel)
        decay = 0.95
        self.opp_aggressions     *= decay
        self.opp_opportunities   *= decay
        for s in self.street_agg:
            self.street_agg[s]   *= decay
            self.street_opp[s]   *= decay
        self.opp_fold_to_raise       *= decay
        self.opp_raise_opportunities *= decay

    # ================================================================
    # HELPER UTILITIES
    # ================================================================

    def _get_rank(self, card_str: str) -> int:
        rank_char = card_str[0]
        if rank_char.isdigit():
            return int(rank_char)
        return {'T': 10, 'J': 11, 'Q': 12, 'K': 13, 'A': 14}[rank_char]

    def _opp_style(self) -> str:
        '''Returns a label for opponent tendency.'''
        if self.opp_opportunities < 5:
            return 'unknown'
        mi = self.maniac_index
        if mi < 0.25:   return 'passive'
        if mi < 0.50:   return 'normal'
        if mi < 0.75:   return 'aggressive'
        return 'maniac'

    def _fold_to_raise_rate(self) -> float:
        if self.opp_raise_opportunities < 3:
            return 0.5   # assume average before we have data
        return self.opp_fold_to_raise / self.opp_raise_opportunities

    def _has_draw(self, my_cards_str: list[str], board_str: list[str]) -> bool:
        '''
        Returns True if we have a flush draw (4 to a flush) or an open-ended
        straight draw.  Used for semi-bluff decisions.
        '''
        all_cards = my_cards_str + board_str
        # Flush draw: 4 cards of same suit where we hold one
        my_suits = {c[1] for c in my_cards_str}
        for suit in my_suits:
            if sum(1 for c in all_cards if c[1] == suit) == 4:
                return True
        # Open-ended straight draw: 4 consecutive ranks including one of ours
        ranks = sorted(set(self._get_rank(c) for c in all_cards))
        for i in range(len(ranks) - 3):
            window = ranks[i:i+4]
            if window[-1] - window[0] == 3:        # 4 consecutive
                my_ranks = {self._get_rank(c) for c in my_cards_str}
                if my_ranks & set(window):          # we hold at least one
                    return True
        return False

    # ================================================================
    # PRE-FLOP EVALUATION  (position-aware)
    # ================================================================

    def _evaluate_preflop(self, my_cards: list[str]) -> int:
        '''
        Returns hand tier 1 (best) – 5 (worst).
        Unchanged from v2; used as a raw score input.
        '''
        card1, card2 = my_cards[0], my_cards[1]
        rank1, rank2 = self._get_rank(card1), self._get_rank(card2)
        suit1, suit2 = card1[1], card2[1]

        score = rank1 + rank2
        if rank1 == rank2:
            if rank1 >= 10: score += 14
            elif rank1 >= 7: score += 8
            else:            score += 3
        else:
            if suit1 == suit2: score += 4
            gap = abs(rank1 - rank2)
            if gap == 1:   score += 1
            elif gap >= 3: score -= (gap - 2)

        if score >= 30:   return 1
        elif score >= 24: return 2
        elif score >= 18: return 3
        elif score >= 13: return 4
        else:             return 5

    def _preflop_action(self, current_state: PokerState) -> object:
        '''
        Position-aware pre-flop strategy.

        Positions:
          SB (is_bb = False) acts first.  They are out-of-position post-flop
          on every street so they need a tighter range.

          BB (is_bb = True) has already posted.  They get a pot-odds discount
          on calls and should defend wider.

        Pot-odds call threshold:
          Call if estimated hand equity > cost_to_call / (pot + cost_to_call)
        '''
        tier     = self._evaluate_preflop(current_state.my_hand)
        ctc      = current_state.cost_to_call
        pot      = current_state.pot
        is_bb    = current_state.is_bb
        style    = self._opp_style()

        # --- Equity approximation per tier (rough heads-up estimates) ---
        tier_equity = {1: 0.78, 2: 0.65, 3: 0.56, 4: 0.48, 5: 0.40}
        equity = tier_equity[tier]

        # Pot-odds threshold: if equity > this, a call is +EV
        pot_odds_threshold = ctc / (pot + ctc) if (pot + ctc) > 0 else 0.0

        # ---- SB (out-of-position, acts first) ----
        # In heads-up, SB should NEVER fold pre-flop when first in.
        # Even tier 4-5 hands have ~40-45% equity vs one opponent,
        # and folding donates the 10-chip blind for free.
        # Default: limp everything, raise strong hands.
        if not is_bb:
            if ctc == 0:  # first in, no raise yet
                if tier == 1:
                    if current_state.can_act(ActionRaise):
                        min_r, max_r = current_state.raise_bounds
                        # Large raise with premium hands - matches v2 aggression
                        return ActionRaise(min(min_r + 200, max_r))
                    return ActionCall()
                elif tier == 2:
                    if current_state.can_act(ActionRaise):
                        min_r, max_r = current_state.raise_bounds
                        # Solid raise with strong hands
                        return ActionRaise(min(min_r + 60, max_r))
                    return ActionCall()
                else:
                    # Tier 3-4-5: limp in — never fold when first in heads-up
                    if current_state.can_act(ActionCall): return ActionCall()
                    return ActionCheck()
            else:
                # Facing a re-raise from BB
                # Now folding can be correct — but only against large bets
                # where pot odds don't justify continuing with weak hands
                if tier == 1:
                    if current_state.can_act(ActionRaise):
                        min_r, max_r = current_state.raise_bounds
                        return ActionRaise(min(min_r + 200, max_r))
                    return ActionCall()
                elif tier <= 3 and equity > pot_odds_threshold:
                    if current_state.can_act(ActionCall): return ActionCall()
                elif tier <= 4 and equity > pot_odds_threshold * 1.1:
                    # Tier 4 needs slightly better odds to continue vs a re-raise
                    if current_state.can_act(ActionCall): return ActionCall()
                else:
                    # Only fold tier 4-5 here when pot odds are genuinely bad
                    if current_state.can_act(ActionCheck): return ActionCheck()
                    return ActionFold()

        # ---- BB (in-position post-flop, already invested) ----
        else:
            if ctc == 0:
                # No raise to face; squeeze hard with tier 1-2, check others
                if tier == 1:
                    if current_state.can_act(ActionRaise):
                        min_r, max_r = current_state.raise_bounds
                        return ActionRaise(min(min_r + 200, max_r))
                    return ActionCheck()
                elif tier == 2:
                    if current_state.can_act(ActionRaise):
                        min_r, max_r = current_state.raise_bounds
                        return ActionRaise(min(min_r + 60, max_r))
                    return ActionCheck()
                return ActionCheck()
            else:
                # Facing a raise: use pot odds + widen vs passive opponents
                equity_needed = pot_odds_threshold
                if style == 'maniac': equity_needed *= 0.8    # call wider vs maniac
                if style == 'passive': equity_needed *= 1.1   # tighten vs passive (they have it)

                if tier == 1:
                    # 3-bet / re-raise always
                    if current_state.can_act(ActionRaise):
                        min_r, max_r = current_state.raise_bounds
                        return ActionRaise(min(min_r + 200, max_r))
                    return ActionCall()
                elif equity > equity_needed:
                    if current_state.can_act(ActionCall): return ActionCall()
                else:
                    if current_state.can_act(ActionCheck): return ActionCheck()
                    return ActionFold()

        # Fallback
        if current_state.can_act(ActionCheck): return ActionCheck()
        return ActionFold()

    # ================================================================
    # AUCTION STRATEGY  (second-price, information-value based)
    # ================================================================

    def _auction_bid(self, current_state: PokerState, rank_class: int) -> int:
        '''
        Second-price auction bid strategy.

        TWO dimensions to consider — not just "do we want info":
          1. How much do WE gain from seeing their card?
          2. How much do we LOSE if THEY see our card cheaply?

        This means strong hands should bid HIGH — not to gather info,
        but to DENY the opponent cheap information about our strong hand.
        If we bid 0 on a strong hand, the opponent bids 1 chip and sees
        one of our hole cards for free. That is a catastrophic leak.

        Bid framework:
          rank 1-3  (strong made): Bid HIGH — deny them cheap info, and
                                   seeing their card confirms our lead.
          rank 4-6  (marginal made): Bid MEDIUM — seeing their card is
                                     genuinely valuable to us.
          On a draw: Bid HIGH — most valuable spot to have info.
          rank 7-8  (weak/high card): Bid LOW — marginal info value,
                                      don't mind if they see our weak hand.
          rank 9    (total miss): Bid 0 — no info value to us, and we
                                  don't care if they see we missed.
        '''
        pot   = current_state.pot
        chips = current_state.my_chips
        style = self._opp_style()

        # --- Case 1: Strong made hand ---
        # Bid aggressively: deny cheap info + confirm our lead
        if rank_class <= 3:
            base = int(pot * 0.40)
            if style == 'maniac': base = int(pot * 0.50)
            return min(base, chips)

        # --- Case 2: On a draw (flush or straight draw) ---
        # Highest info value — seeing their card tells us if we're
        # drawing live or drawing dead. Bid aggressively.
        has_draw = self._has_draw(current_state.my_hand, current_state.board)
        if has_draw:
            base = int(pot * 0.25)
            if style == 'maniac': base = int(pot * 0.35)
            return min(base, chips)

        # --- Case 3: Marginal made hand (flush, straight, two-pair, top pair) ---
        # Seeing their card meaningfully changes our post-flop plan.
        if rank_class in [4, 5, 6]:
            base = int(pot * 0.15)
            if style in ['aggressive', 'maniac']: base = int(pot * 0.20)
            return min(base, chips)

        # --- Case 4: Weak pair / bottom pair ---
        # Some info value but we'll fold to heavy action anyway.
        if rank_class == 7:
            base = int(pot * 0.07)
            return min(base, chips)

        # --- Case 5: High card only ---
        # Low info value — small probe bid.
        if rank_class == 8:
            base = int(pot * 0.03)
            return min(base, chips)

        # --- Case 6: Total miss (rank 9) ---
        # No info value, and we don't care if they see we missed.
        return 0

    # ================================================================
    # RIVER VULNERABILITY CHECK  (O(1) heuristic)
    # ================================================================

    def _is_river_vulnerable(self, my_cards_str: list[str], board_str: list[str], rank_class: int) -> bool:
        board_suits = [c[1] for c in board_str]
        board_ranks = [self._get_rank(c) for c in board_str]
        my_ranks    = [self._get_rank(c) for c in my_cards_str]

        suit_counts     = {s: board_suits.count(s) for s in set(board_suits)}
        max_suit_count  = max(suit_counts.values()) if suit_counts else 0
        board_is_paired = any(board_ranks.count(r) >= 2 for r in set(board_ranks))

        # Flush vulnerability
        if rank_class == 4:
            if board_is_paired:
                return True
            flush_suit = next((s for s, c in suit_counts.items() if c >= 3), None)
            if flush_suit:
                my_flush_ranks = [self._get_rank(c) for c in my_cards_str if c[1] == flush_suit]
                if my_flush_ranks and max(my_flush_ranks) < 14:   # fixed: was 13 (King), now 14 (Ace)
                    return True

        # Straight vulnerability
        elif rank_class == 5:
            if board_is_paired:  return True
            if max_suit_count >= 3: return True
            # Check if we hold both ends of the straight (not just the dummy end)
            my_card_ranks = set(my_ranks)
            all_ranks = sorted(set(board_ranks + my_ranks))
            straight_found = False
            for i in range(len(all_ranks) - 4):
                window = all_ranks[i:i+5]
                if window[-1] - window[0] == 4 and len(set(window)) == 5:
                    if my_card_ranks & set(window):
                        straight_found = True
                        # Dummy-end check: our highest rank is below board's high ranks
                        if max(my_ranks) < max(board_ranks) - 1:
                            return True
            if not straight_found:
                return True   # we don't actually make the straight somehow

        # Trips / Two Pair vulnerability
        elif rank_class in [6, 7]:
            if max_suit_count >= 3: return True
            unique_board_ranks = sorted(set(board_ranks))
            for i in range(len(unique_board_ranks) - 2):
                if unique_board_ranks[i+2] - unique_board_ranks[i] <= 4:
                    return True

        return False

    # ================================================================
    # AGGRESSION TRACKING
    # ================================================================

    def _track_aggression(self, current_state: PokerState) -> None:
        street = current_state.street
        if street in ['pre-flop', 'auction']:
            return

        if street != self.last_street:
            self.last_street = street
            self.street_opportunity_logged = False

        if not self.street_opportunity_logged:
            self.street_opportunity_logged = True
            self.opp_opportunities += 1
            if street in self.street_opp:
                self.street_opp[street] += 1

            if current_state.cost_to_call > (current_state.pot * 0.5):
                self.opp_aggressions += 1
                if street in self.street_agg:
                    self.street_agg[street] += 1

    # ================================================================
    # MAIN DECISION
    # ================================================================

    def get_move(self, game_info: GameInfo, current_state: PokerState):
        self._track_aggression(current_state)

        my_cards_str = current_state.my_hand
        board_str    = current_state.board
        street       = current_state.street
        pot          = current_state.pot
        style        = self._opp_style()
        is_maniac    = (style == 'maniac') and (game_info.round_num > 10)

        # ==========================================
        # PRE-FLOP
        # ==========================================
        if street == 'pre-flop':
            action = self._preflop_action(current_state)
            self.last_action_was_raise = isinstance(action, ActionRaise)
            return action

        # --- Convert cards for Treys ---
        treys_hand  = [Card.new(c) for c in my_cards_str]
        treys_board = [Card.new(c) for c in board_str]
        hand_rank   = self.evaluator.evaluate(treys_board, treys_hand)
        rank_class  = self.evaluator.get_rank_class(hand_rank)

        # ==========================================
        # SNEAK PEEK AUCTION
        # ==========================================
        if street == 'auction':
            bid_amt = self._auction_bid(current_state, rank_class)
            return ActionBid(bid_amt)

        # ==========================================
        # POST-FLOP: BOARD / VULNERABILITY CHECKS
        # ==========================================
        is_playing_board = False
        my_ranks    = [self._get_rank(c) for c in my_cards_str]
        board_ranks = [self._get_rank(c) for c in board_str]
        hole_cards_connect = (my_ranks[0] == my_ranks[1]) or \
                             (my_ranks[0] in board_ranks) or \
                             (my_ranks[1] in board_ranks)

        if rank_class in [6, 7, 8] and not hole_cards_connect:
            is_playing_board = True

        if len(board_str) == 5 and not is_playing_board:
            board_val = self.evaluator.evaluate(treys_board[:2], treys_board[2:])
            if hand_rank >= board_val:
                is_playing_board = True

        if is_playing_board:
            rank_class = 9

        # River vulnerability
        vulnerable_river = False
        if street == 'river' and rank_class <= 6:
            vulnerable_river = self._is_river_vulnerable(my_cards_str, board_str, rank_class)
            if current_state.opp_revealed_cards and not vulnerable_river:
                opp_card = current_state.opp_revealed_cards[0]
                opp_rank = self._get_rank(opp_card)
                opp_suit = opp_card[1]
                board_suits = [c[1] for c in board_str]
                if board_suits.count(opp_suit) >= 3 and opp_rank >= 12:
                    vulnerable_river = True

        playing_cautious = False
        if current_state.opp_revealed_cards:
            opp_card = current_state.opp_revealed_cards[0]
            if self._get_rank(opp_card) >= 13 and rank_class >= 8:
                playing_cautious = True

        # ==========================================
        # BLUFFING FRAMEWORK
        # ==========================================
        # --- Pure river bluff on total miss ---
        # Triggered when: rank_class == 9, we check-folded otherwise,
        # and a random roll beats RIVER_BLUFF_FREQ.
        # Only bluff if fold-to-raise rate suggests opp is foldable.
        if (street == 'river'
                and rank_class == 9
                and current_state.cost_to_call == 0
                and self.RIVER_BLUFF_FREQ > 0
                and self._fold_to_raise_rate() > 0.45
                and random.random() < self.RIVER_BLUFF_FREQ):
            if current_state.can_act(ActionRaise):
                min_r, max_r = current_state.raise_bounds
                bluff_amt    = min_r + int(pot * self.BLUFF_BET_FRAC)
                self.last_action_was_raise = True
                return ActionRaise(min(bluff_amt, max_r))

        # --- Semi-bluff raise on flop/turn with a draw ---
        if (street in ['flop', 'turn']
                and rank_class >= 8
                and self.SEMI_BLUFF_FREQ > 0
                and self._has_draw(my_cards_str, board_str)
                and current_state.cost_to_call == 0
                and random.random() < self.SEMI_BLUFF_FREQ):
            if current_state.can_act(ActionRaise):
                min_r, max_r = current_state.raise_bounds
                semi_amt     = min_r + int(pot * self.BLUFF_BET_FRAC)
                self.last_action_was_raise = True
                return ActionRaise(min(semi_amt, max_r))

        # ==========================================
        # POST-FLOP VALUE BETTING
        # ==========================================
        if rank_class <= 6:
            if street == 'river' and vulnerable_river:
                # Check first to gather info if we're BB and acting first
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
                    raise_amt    = min_r + int(pot * 0.6)
                    self.last_action_was_raise = True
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

        else:  # total miss
            if current_state.can_act(ActionCheck): return ActionCheck()
            return ActionFold()


if __name__ == '__main__':
    run_bot(Player(), parse_args())