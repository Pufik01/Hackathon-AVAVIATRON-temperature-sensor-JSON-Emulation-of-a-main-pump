#!/usr/bin/env python3
"""
Sensor Data Generator - Producer Module
Generates random temperature readings for active pumps every N seconds.
Respects the stopped_pumps.json exclusion list.

Usage:
    python generator.py [--output sensor_data.jsonl] [--interval 5] [--state stopped_pumps.json]
"""

import sys
import json
import time
import random
import argparse
from pathlib import Path
from datetime import datetime, timezone
from typing import Set, List, Tuple


class SensorDataGenerator:
    """
    Generates realistic temperature data for industrial pumps.

    Temperature distribution:
    - 70%: Normal range (35-45°C)
    - 20%: Warning range (30-35 or 45-50°C)
    - 10%: Critical range (<30 or >50°C) - triggers STOP
    """

    VALID_PUMP_IDS: List[int] = [1, 2, 3, 4]

    # Temperature ranges with probabilities: (min, max, probability)
    TEMP_PROFILES: List[Tuple[float, float, float]] = [
        (35.0, 45.0, 0.70),  # Normal
        (30.0, 35.0, 0.10),  # Warning low
        (45.0, 50.0, 0.10),  # Warning high
        (25.0, 30.0, 0.05),  # Critical low
        (50.0, 55.0, 0.05),  # Critical high
    ]

    def __init__(self, state_file: str = "stopped_pumps.json"):
        self.state_file = Path(state_file)
        self.stopped_pumps: Set[int] = set()
        self._load_state()

    def _load_state(self) -> None:
        """Load stopped pumps from shared state file."""
        if not self.state_file.exists():
            return
        try:
            with open(self.state_file, 'r') as f:
                data = json.load(f)
                self.stopped_pumps = set(data.get('stopped', []))
                if self.stopped_pumps:
                    print(f"📋 Loaded excluded pumps: {sorted(self.stopped_pumps)}",
                          file=sys.stderr)
        except (json.JSONDecodeError, IOError) as e:
            print(f"Warning: Could not load state: {e}", file=sys.stderr)

    def _generate_temperature(self) -> float:
        """Generate temperature based on weighted probability distribution."""
        r = random.random()
        cumulative = 0.0

        for min_t, max_t, prob in self.TEMP_PROFILES:
            cumulative += prob
            if r <= cumulative:
                return round(random.uniform(min_t, max_t), 1)

        # Fallback to normal range
        return round(random.uniform(35.0, 45.0), 1)

    def get_active_pumps(self) -> List[int]:
        """Return list of pumps that are not stopped."""
        self._load_state()  # Refresh state each iteration
        return [pid for pid in self.VALID_PUMP_IDS if pid not in self.stopped_pumps]

    def generate_reading(self, pump_id: int) -> dict:
        """Generate a single sensor reading."""
        return {
            "pump_id": pump_id,
            "ts": datetime.now(timezone.utc).isoformat(timespec='seconds'),
            "temp": self._generate_temperature()
        }

    def write_reading(self, data: dict, output_path: Path) -> None:
        """Append reading to JSONL file."""
        try:
            with open(output_path, 'a', encoding='utf-8') as f:
                f.write(json.dumps(data) + '\n')
                f.flush()
        except IOError as e:
            print(f"Error writing to {output_path}: {e}", file=sys.stderr)


def main():
    parser = argparse.ArgumentParser(description="Sensor Data Generator")
    parser.add_argument('--output', '-o', default='sensor_data.jsonl',
                        help='Output JSONL file path')
    parser.add_argument('--interval', '-t', type=float, default=5.0,
                        help='Generation interval in seconds')
    parser.add_argument('--state', '-s', default='stopped_pumps.json',
                        help='Shared state file for stopped pumps')
    parser.add_argument('--clear', action='store_true',
                        help='Clear output file on start')
    args = parser.parse_args()

    generator = SensorDataGenerator(state_file=args.state)
    output_path = Path(args.output)

    # Optional: clear output file
    if args.clear and output_path.exists():
        output_path.unlink()
        print(f"🗑️  Cleared {output_path}", file=sys.stderr)

    print(f"🚀 Generator started", file=sys.stderr)
    print(f"📤 Output: {args.output}", file=sys.stderr)
    print(f"⏱️  Interval: {args.interval}s", file=sys.stderr)
    print(f"🔄 Active pumps: {generator.VALID_PUMP_IDS}", file=sys.stderr)
    print("-" * 60, file=sys.stderr)

    iteration = 0

    try:
        while True:
            active_pumps = generator.get_active_pumps()

            if not active_pumps:
                print("⚠️  All pumps stopped. Generator idle. Waiting...", file=sys.stderr)
                time.sleep(args.interval)
                continue

            # Generate one reading per iteration (random active pump)
            pump_id = random.choice(active_pumps)
            reading = generator.generate_reading(pump_id)
            generator.write_reading(reading, output_path)

            # Log to stderr for visibility
            status_hint = ""
            t = reading['temp']
            if t < 30 or t > 50:
                status_hint = "🛑 CRITICAL"
            elif t < 35 or t > 45:
                status_hint = "⚠️  WARNING"
            else:
                status_hint = "✅ OK"

            print(f"[{iteration + 1}] Pump {pump_id}: {reading['temp']}°C {status_hint}",
                  file=sys.stderr)

            iteration += 1
            time.sleep(args.interval)

    except KeyboardInterrupt:
        print(f"\n👋 Generator stopped after {iteration} iterations", file=sys.stderr)
        sys.exit(0)


if __name__ == "__main__":
    main()