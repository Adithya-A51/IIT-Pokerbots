from pkbot.actions import ActionFold, ActionCall, ActionCheck, ActionRaise, ActionBid
from pkbot.states import GameInfo, PokerState
from pkbot.base import BaseBot
from pkbot.runner import parse_args, run_bot
import eval7

# 1. COMPLETE PREFLOP LOOKUP TABLE (169 Hands)
# Raw all-in equity vs a random hand used for Pre-flop and Auction stages.
PREFLOP_EQUITY = {
    'AA': 0.852, 'KK': 0.824, 'QQ': 0.799, 'JJ': 0.775, 'TT': 0.751, '99': 0.716, '88': 0.691, '77': 0.662, '66': 0.632, '55': 0.603, '44': 0.570, '33': 0.536, '22': 0.503,
    'AKs': 0.670, 'AQs': 0.661, 'AJs': 0.654, 'ATs': 0.647, 'A9s': 0.630, 'A8s': 0.621, 'A7s': 0.610, 'A6s': 0.599, 'A5s': 0.599, 'A4s': 0.589, 'A3s': 0.580, 'A2s': 0.570,
    'AKo': 0.653, 'AQo': 0.644, 'AJo': 0.635, 'ATo': 0.627, 'A9o': 0.608, 'A8o': 0.598, 'A7o': 0.585, 'A6o': 0.573, 'A5o': 0.573, 'A4o': 0.562, 'A3o': 0.551, 'A2o': 0.540,
    'KQs': 0.634, 'KJs': 0.626, 'KTs': 0.619, 'K9s': 0.600, 'K8s': 0.588, 'K7s': 0.578, 'K6s': 0.568, 'K5s': 0.558, 'K4s': 0.547, 'K3s': 0.537, 'K2s': 0.526,
    'KQo': 0.614, 'KJo': 0.605, 'KTo': 0.597, 'K9o': 0.576, 'K8o': 0.562, 'K7o': 0.551, 'K6o': 0.539, 'K5o': 0.528, 'K4o': 0.515, 'K3o': 0.504, 'K2o': 0.492,
    'QJs': 0.603, 'QTs': 0.595, 'Q9s': 0.576, 'Q8s': 0.564, 'Q7s': 0.551, 'Q6s': 0.540, 'Q5s': 0.529, 'Q4s': 0.517, 'Q3s': 0.506, 'Q2s': 0.495,
    'QJo': 0.580, 'QTo': 0.571, 'Q9o': 0.550, 'Q8o': 0.536, 'Q7o': 0.521, 'Q6o': 0.508, 'Q5o': 0.496, 'Q4o': 0.483, 'Q3o': 0.470, 'Q2o': 0.457,
    'JTs': 0.575, 'J9s': 0.556, 'J8s': 0.541, 'J7s': 0.527, 'J6s': 0.515, 'J5s': 0.503, 'J4s': 0.490, 'J3s': 0.478, 'J2s': 0.467,
    'JTo': 0.550, 'J9o': 0.528, 'J8o': 0.510, 'J7o': 0.494, 'J6o': 0.480, 'J5o': 0.467, 'J4o': 0.452, 'J3o': 0.439, 'J2o': 0.426,
    'T9s': 0.540, 'T8s': 0.523, 'T7s': 0.508, 'T6s': 0.493, 'T5s': 0.480, 'T4s': 0.466, 'T3s': 0.453, 'T2s': 0.441,
    'T9o': 0.510, 'T8o': 0.489, 'T7o': 0.472, 'T6o': 0.455, 'T5o': 0.440, 'T4o': 0.424, 'T3o': 0.409, 'T2o': 0.395,
    '98s': 0.508, '97s': 0.490, '96s': 0.474, '95s': 0.458, '94s': 0.443, '93s': 0.429, '92s': 0.415,
    '98o': 0.474, '97o': 0.453, '96o': 0.434, '95o': 0.416, '94o': 0.399, '93o': 0.383, '92o': 0.367,
    '87s': 0.478, '86s': 0.459, '85s': 0.442, '84s': 0.424, '83s': 0.409, '82s': 0.395,
    '87o': 0.440, '86o': 0.418, '85o': 0.398, '84o': 0.378, '83o': 0.360, '82o': 0.344,
    '76s': 0.457, '75s': 0.437, '74s': 0.417, '73s': 0.399, '72s': 0.383,
    '76o': 0.415, '75o': 0.392, '74o': 0.369, '73o': 0.348, '72o': 0.330,
    '65s': 0.441, '64s': 0.419, '63s': 0.399, '62s': 0.380,
    '65o': 0.396, '64o': 0.370, '63o': 0.348, '62o': 0.326,
    '54s': 0.429, '53s': 0.407, '52s': 0.386,
    '54o': 0.382, '53o': 0.356, '52o': 0.332,
    '43s': 0.404, '42s': 0.380,
    '43o': 0.352, '42o': 0.324,
    '32s': 0.370, '32o': 0.312
}

class Player(BaseBot):
    def __init__(self) -> None:
        """Called once at start of 1000 rounds. Sets up memory."""
        self.revealed_card = None
        self.opp_actions = [] # Tracks opponent aggression
        self.round_count = 0

    def on_hand_start(self, game_info: GameInfo, current_state: PokerState) -> None:
        """Called at start of every hand. Resets hand-specific info."""
        self.revealed_card = None
        self.round_count += 1

    def on_hand_end(self, game_info: GameInfo, current_state: PokerState) -> None:
        """Called after hand finishes. Use to analyze opponent for bluff-counting."""
        pass

    def get_hand_key(self, cards):
        """Converts cards to lookup key (e.g., 'AKo', 'AA')."""
        ranks = '23456789TJQKA'
        if len(cards) < 2: return '72o'
        r1, s1 = cards[0][0], cards[0][1]
        r2, s2 = cards[1][0], cards[1][1]
        if ranks.index(r1) < ranks.index(r2): r1, r2 = r2, r1
        if r1 == r2: return f"{r1}{r2}"
        return f"{r1}{r2}s" if s1 == s2 else f"{r1}{r2}o"

    def get_move(self, game_info: GameInfo, current_state: PokerState):
        street = current_state.street
        my_cards = current_state.my_hand
        board_cards = getattr(current_state, 'board_cards', [])
        pot_size = getattr(current_state, 'pot', 0)
        
        # Adaptive Thresholds: Play tighter if we've been losing, wider if bluffing
        # Default safe threshold is 0.45.
        call_threshold = 0.45 

        # ---------------------------------------------------------
        # PREFLOP: Lookup Table Efficiency [cite: 47, 63]
        # ---------------------------------------------------------
        if street == 'pre-flop':
            hand_key = self.get_hand_key(my_cards[:2])
            equity = PREFLOP_EQUITY.get(hand_key, 0.45)
            
            if current_state.can_act(ActionRaise):
                min_r, max_r = current_state.raise_bounds 
                if equity > 0.80: # Premium: Big Raise
                    return ActionRaise(min(max_r, max(min_r, int(pot_size * 2.5))))
                elif equity > 0.65: # Strong: Normal Raise
                    return ActionRaise(min_r)
            
            return ActionCall() if equity > call_threshold else (ActionCheck() if current_state.can_act(ActionCheck) else ActionFold())

        # ---------------------------------------------------------
        # AUCTION: Sneak Peek Strategy [cite: 10, 49, 81]
        # ---------------------------------------------------------
        elif street == 'auction':
            hand_key = self.get_hand_key(my_cards[:2])
            equity = PREFLOP_EQUITY.get(hand_key, 0.45)
            # Bid to win if hand is strong. Second-price means we pay lower bid.
            bid_amt = int(pot_size * 0.20) if equity > 0.7 else int(pot_size * 0.05)
            return ActionBid(min(bid_amt, current_state.my_chips))

        # ---------------------------------------------------------
        # POSTFLOP: Iterative Monte Carlo [cite: 50, 52, 54]
        # ---------------------------------------------------------
        else:
            # Capture the revealed card if we won the auction 
            if hasattr(current_state, 'revealed_card') and current_state.revealed_card:
                self.revealed_card = eval7.Card(current_state.revealed_card)

            # Limit iterations to ensure response is < 20ms [cite: 95, 97]
            num_iterations = 200 
            my_eval7 = [eval7.Card(c) for c in my_cards]
            board_eval7 = [eval7.Card(c) for c in board_cards]
            known = my_eval7 + board_eval7
            if self.revealed_card: known.append(self.revealed_card)

            wins, ties = 0, 0
            for _ in range(num_iterations):
                deck = eval7.Deck()
                for c in known: deck.cards.remove(c)
                deck.shuffle()
                
                # Draw for opponent: 1 card if we know one, else 2 [cite: 82]
                opp_draw = 1 if self.revealed_card else 2
                remaining_board = 5 - len(board_eval7)
                draws = deck.peek(opp_draw + remaining_board)
                
                opp_hole = [self.revealed_card] + draws[:1] if self.revealed_card else draws[:2]
                sim_board = board_eval7 + draws[opp_draw:]
                
                my_val = eval7.evaluate(my_eval7 + sim_board)
                opp_val = eval7.evaluate(opp_hole + sim_board)
                
                if my_val > opp_val: wins += 1
                elif my_val == opp_val: ties += 1
            
            mc_equity = (wins + (ties / 2.0)) / num_iterations

            # Action Logic based on MC Equity
            if current_state.can_act(ActionRaise):
                min_r, max_r = current_state.raise_bounds
                # Value Bet
                if mc_equity > 0.85: return ActionRaise(min(max_r, max(min_r, int(pot_size * 0.8))))
                # Thin Value / Bluff (Aggressive Play)
                if mc_equity > 0.65: return ActionRaise(min(max_r, max(min_r, int(pot_size * 0.4))))

            # Mathematical Play (Call/Check)
            if mc_equity > call_threshold or current_state.can_act(ActionCheck):
                return ActionCheck() if current_state.can_act(ActionCheck) else ActionCall()
            
            # Safe Play (Fold)
            return ActionFold()

if __name__ == '__main__':
    run_bot(Player(), parse_args())