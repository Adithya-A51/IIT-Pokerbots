import re
import os
import glob
import matplotlib.pyplot as plt

def analyze_and_plot_glog(filepath, summary_file, drastic_threshold):
    print(f"\nAnalyzing {filepath} ...")
    
    with open(filepath, 'r') as f:
        lines = f.readlines()

    # Dictionary to store each player's award per round
    player_awards = {}
    current_round = None

    for line in lines:
        line = line.strip()
        
        # Identify the start of a round and get the round number
        round_match = re.match(r'Round #(\d+),', line)
        if round_match:
            current_round = int(round_match.group(1))
            continue

        # Extract the awards at the end of the round
        award_match = re.match(r'^(.*?) awarded (-?\d+)$', line)
        if award_match and current_round is not None:
            player = award_match.group(1)
            award = int(award_match.group(2))

            if player not in player_awards:
                player_awards[player] = {}

            player_awards[player][current_round] = award

    if not player_awards:
        print("No valid data found in this file.")
        return

    players = list(player_awards.keys())
    filename = os.path.basename(filepath)
    
    # Write the filename header to the summary text file
    summary_file.write(f"File: {filename}\n")
    
    # Initialize the plot
    plt.figure(figsize=(10, 6))

    for player in players:
        # Sort rounds to ensure correct chronological order
        rounds = sorted(player_awards[player].keys())
        awards = [player_awards[player][r] for r in rounds]

        # Calculate cumulative bankroll and find drastic changes
        bankroll = []
        current_bankroll = 0
        drastic_changes = []

        for r, a in zip(rounds, awards):
            current_bankroll += a
            bankroll.append(current_bankroll)
            
            # Check if the award meets or exceeds our drastic threshold
            if abs(a) >= drastic_threshold:
                drastic_changes.append((r, a))

        # Write the stats to the summary text file
        summary_file.write(f"  Team: {player} | Final Bankroll: {current_bankroll}\n")
        
        if drastic_changes:
            summary_file.write(f"    Drastic Swings (Threshold: +/-{drastic_threshold}):\n")
            for r, a in drastic_changes:
                sign = "+" if a > 0 else ""
                summary_file.write(f"      - Round #{r}: {sign}{a}\n")
        else:
            summary_file.write(f"    No drastic swings over +/-{drastic_threshold} recorded.\n")

        # Add player data to the plot
        plt.plot(rounds, bankroll, label=f"{player}", marker='o', markersize=4, linewidth=2)

    # Add a separator in the text file for the next game
    summary_file.write("-" * 60 + "\n")

    # Format the graph
    plt.title(f"Bankroll Progression - {filename}", fontsize=14)
    plt.xlabel("Round Number", fontsize=12)
    plt.ylabel("Bankroll", fontsize=12)
    plt.axhline(0, color='black', linewidth=1, linestyle='--') # 0 bankroll baseline
    plt.legend()
    plt.grid(True, alpha=0.5)
    plt.tight_layout()
    
    # Save the figure as an image file
    save_path = filepath.replace('.glog', '.png')
    plt.savefig(save_path, dpi=300)
    print(f"Saved graph as: {save_path}")
    
    # Clear the current figure's memory
    plt.close()

if __name__ == "__main__":
    glog_files = glob.glob('*.glog')
    
    # --- SET YOUR THRESHOLD HERE ---
    # Any win or loss greater than or equal to this number will be logged.
    DRASTIC_THRESHOLD = 500
    
    if not glog_files:
        print("No .glog files found in the current directory.")
        print("Please place your .glog files here or update the path.")
    else:
        # Create or overwrite the summary text file
        summary_filename = "pokerbot_summary_stats.txt"
        with open(summary_filename, 'w') as summary_file:
            summary_file.write("=== POKERBOT TOURNAMENT SUMMARY ===\n\n")
            
            # Process each log file
            for file in glog_files:
                analyze_and_plot_glog(file, summary_file, DRASTIC_THRESHOLD)
                
        print(f"\nAll files processed! Summary statistics saved to: {summary_filename}")