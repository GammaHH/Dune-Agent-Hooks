"""Example only: replace with project-owned acceptance checks."""
import argparse
import json

parser = argparse.ArgumentParser()
parser.add_argument('--agent', choices=['codex', 'claude'], required=True)
parser.parse_args()
print(json.dumps({'decision': 'block', 'reason': 'Example checker: implement project acceptance checks.'}))
