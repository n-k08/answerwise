"""Opt-in Gemini diagnostic; never writes application records.

python scripts/model_smoke.py --image path/to/handwritten-page.png
This sends the supplied image to Google Gemini using the server API key.
"""
import argparse
import json
import sys
from pathlib import Path
sys.path.insert(0, str(Path(__file__).resolve().parents[1] / 'backend'))
from app.config import settings
from app.models import models
from app.schemas import Understanding

if __name__ == '__main__':
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--image', type=Path)
    parser.add_argument('--model', help='Override Gemini model for this diagnostic only')
    args = parser.parse_args()
    if args.model:
        settings.gemini_model = args.model
    print('Gemini structured inference:', flush=True)
    print(json.dumps(models.ask('Answer Understanding Agent', {
        'question': 'What is encapsulation?',
        'student_answer': 'Data and methods are grouped in a class.',
        'task': 'Identify concepts and relevant meaning; do not award marks.',
    }, Understanding), indent=2), flush=True)
    if args.image:
        print('Gemini page transcription:', flush=True)
        print(json.dumps(models.recognize_page(str(args.image)), indent=2), flush=True)
