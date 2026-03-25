#!/usr/bin/env python3
"""
Temperature Control System - Consumer Module
"""

import sys
import json
import argparse
import os
import time
from collections import deque
from typing import Dict, List, Optional, Set
from pathlib import Path


class PumpMonitor:
    def __init__(self, pump_id: int, window_size: int = 10):
        self.pump_id = pump_id
        self.window_size = window_size
        self.temperatures = deque(maxlen=window_size)

    def add_reading(self, temp: float) -> None:
        self.temperatures.append(temp)

    def get_sma(self) -> float:
        if not self.temperatures:
            return 0.0
        return round(sum(self.temperatures) / len(self.temperatures), 2)


class TemperatureControlSystem:
    VALID_PUMP_IDS = {1, 2, 3, 4}
    SMA_WINDOW = 10
    TEMP_MIN_CRITICAL = 30.0
    TEMP_MAX_CRITICAL = 50.0
    TEMP_MIN_OPTIMAL = 35.0
    TEMP_MAX_OPTIMAL = 45.0

    def __init__(self, state_file: str = "stopped_pumps.json"):
        self.state_file = Path(state_file)
        self.pumps = {
            pid: PumpMonitor(pid, self.SMA_WINDOW)
            for pid in self.VALID_PUMP_IDS
        }
        self.stopped_pumps = self._load_stopped_pumps()

    def _load_stopped_pumps(self) -> Set[int]:
        if not self.state_file.exists():
            return set()
        try:
            with open(self.state_file, 'r', encoding='utf-8') as f:
                loaded = json.load(f)
                return set(loaded.get('stopped', []))
        except (json.JSONDecodeError, IOError):
            return set()

    def _save_stopped_pumps(self) -> None:
        try:
            with open(self.state_file, 'w', encoding='utf-8') as f:
                json.dump({'stopped': list(self.stopped_pumps)}, f, indent=2)
        except IOError as e:
            print(f"Warning: Could not save state: {e}", file=sys.stderr)

    def _determine_status(self, temp: float) -> str:
        if temp < self.TEMP_MIN_CRITICAL or temp > self.TEMP_MAX_CRITICAL:
            return 'STOP'
        elif temp < self.TEMP_MIN_OPTIMAL or temp > self.TEMP_MAX_OPTIMAL:
            return 'WARNING'
        return 'OK'

    def process_reading(self, data: dict) -> List[str]:
        outputs = []
        try:
            pump_id = data.get('pump_id')
            temp = data.get('temp')
            ts = data.get('ts', 'N/A')

            if pump_id not in self.VALID_PUMP_IDS:
                raise ValueError(f"Invalid pump_id: {pump_id}")
            if not isinstance(temp, (int, float)):
                raise ValueError(f"Invalid temp: {temp}")

            temp = float(temp)

            if pump_id in self.stopped_pumps:
                return [f"Pump {pump_id} | SKIPPED (stopped)"]

            monitor = self.pumps[pump_id]
            monitor.add_reading(temp)
            avg = monitor.get_sma()
            status = self._determine_status(temp)

            outputs.append(f"Pump {pump_id} | Avg: {avg} | Status: {status} | ts: {ts}")

            if status == 'STOP':
                self.stopped_pumps.add(pump_id)
                self._save_stopped_pumps()
                outputs.append(f"STOP PUMP {pump_id} - ADDED TO EXCLUSION LIST")
            elif status == 'WARNING':
                outputs.append(f"WARNING PUMP {pump_id}")

            return outputs

        except (KeyError, TypeError, ValueError) as e:
            print(f"Error processing reading: {e}", file=sys.stderr)
            return []


def parse_line(line: str) -> Optional[dict]:
    line = line.strip()
    if not line:
        return None
    try:
        parsed = json.loads(line)
        if not isinstance(parsed, dict):
            raise ValueError("Root must be JSON object")
        return parsed
    except json.JSONDecodeError as e:
        print(f"JSON parse error: {e}", file=sys.stderr)
        return None


def tail_file(filepath: Path, poll_interval: float = 0.5):
    with open(filepath, 'r', encoding='utf-8') as f:
        f.seek(0, 2)
        while True:
            line = f.readline()
            if line:
                yield line
            else:
                time.sleep(poll_interval)
                try:
                    current_pos = f.tell()
                    file_size = os.path.getsize(filepath)
                    if file_size < current_pos:
                        f.seek(0)
                except FileNotFoundError:
                    break


def main():
    parser = argparse.ArgumentParser(description="Temperature Control System")
    parser.add_argument('--input', '-i', default='sensor_data.jsonl',
                        help='Input JSONL file path')
    parser.add_argument('--state', '-s', default='stopped_pumps.json',
                        help='State file for stopped pumps')
    parser.add_argument('--once', action='store_true',
                        help='Process file once and exit (no tail mode)')
    args = parser.parse_args()

    system = TemperatureControlSystem(state_file=args.state)
    input_path = Path(args.input)

    print("Temperature Control System started", file=sys.stderr)
    print(f"Input: {args.input}", file=sys.stderr)
    print(f"State: {args.state}", file=sys.stderr)
    print(f"Monitoring pumps: {sorted(system.pumps.keys())}", file=sys.stderr)
    print("-" * 60, file=sys.stderr)

    if args.once:
        if not input_path.exists():
            print(f"Error: Input file not found: {input_path}", file=sys.stderr)
            sys.exit(1)

        with open(input_path, 'r', encoding='utf-8') as f:
            for line in f:
                parsed = parse_line(line)
                if parsed is None:
                    continue
                for output in system.process_reading(parsed):
                    print(output)
                    sys.stdout.flush()
    else:
        print("Running in tail mode (Ctrl+C to stop)", file=sys.stderr)

        while not input_path.exists():
            print(f"Waiting for {input_path}...", file=sys.stderr)
            time.sleep(1)

        for line in tail_file(input_path):
            parsed = parse_line(line)
            if parsed is None:
                continue
            for output in system.process_reading(parsed):
                print(output)
                sys.stdout.flush()


if __name__ == "__main__":
    try:
        main()
    except KeyboardInterrupt:
        print("\nShutdown requested, exiting...", file=sys.stderr)
        sys.exit(0)