import sys
import json
from collections import deque
from typing import Dict, Optional, List


class PumpMonitor:
    """
    Monitors temperature for a single pump with SMA calculation.

    Attributes:
        pump_id: Unique identifier of the pump (1-4)
        window_size: Number of readings for SMA calculation
        temperatures: Deque storing recent temperature readings
    """

    def __init__(self, pump_id: int, window_size: int = 10):
        self.pump_id = pump_id
        self.window_size = window_size
        self.temperatures: deque = deque(maxlen=window_size)

    def add_reading(self, temp: float) -> None:
        """Add a new temperature reading to the sliding window."""
        self.temperatures.append(temp)

    def get_sma(self) -> float:
        """
        Calculate Simple Moving Average over available readings.

        Returns:
            Rounded SMA value (2 decimal places)
        """
        if not self.temperatures:
            return 0.0
        return round(sum(self.temperatures) / len(self.temperatures), 2)


class TemperatureControlSystem:
    """
    Main system managing temperature monitoring for multiple pumps.

    Thresholds:
        CRITICAL STOP: temp < 30.0 OR temp > 50.0
        WARNING: temp outside 35.0-45.0 but within 30.0-50.0
        NORMAL: 35.0 <= temp <= 45.0
    """

    VALID_PUMP_IDS: set = {1, 2, 3, 4}
    SMA_WINDOW: int = 10

    # Temperature thresholds
    TEMP_MIN_CRITICAL: float = 30.0
    TEMP_MAX_CRITICAL: float = 50.0
    TEMP_MIN_OPTIMAL: float = 35.0
    TEMP_MAX_OPTIMAL: float = 45.0

    def __init__(self):
        """Initialize monitors for all valid pumps."""
        self.pumps: Dict[int, PumpMonitor] = {
            pump_id: PumpMonitor(pump_id, self.SMA_WINDOW)
            for pump_id in self.VALID_PUMP_IDS
        }

    def _determine_status(self, temp: float) -> str:
        """
        Determine operational status based on current temperature.

        Args:
            temp: Current temperature reading

        Returns:
            Status string: 'STOP', 'WARNING', or 'OK'
        """
        if temp < self.TEMP_MIN_CRITICAL or temp > self.TEMP_MAX_CRITICAL:
            return 'STOP'
        elif temp < self.TEMP_MIN_OPTIMAL or temp > self.TEMP_MAX_OPTIMAL:
            return 'WARNING'
        return 'OK'

    def process_reading(self, data: dict) -> List[str]:
        """
        Process a single temperature reading and generate output lines.

        Args:
            data: Parsed JSON object with pump_id, ts, temp

        Returns:
            List of output strings (status line + optional alerts)
        """
        outputs = []

        try:
            # Extract and validate fields
            pump_id = data.get('pump_id')
            temp = data.get('temp')

            if pump_id not in self.VALID_PUMP_IDS:
                raise ValueError(f"Invalid pump_id: {pump_id}")
            if not isinstance(temp, (int, float)):
                raise ValueError(f"Invalid temp value: {temp}")

            temp = float(temp)
            monitor = self.pumps[pump_id]
            monitor.add_reading(temp)

            # Calculate metrics
            avg = monitor.get_sma()
            status = self._determine_status(temp)

            # Main status line (always output)
            outputs.append(f"Pump {pump_id} | Avg: {avg} | Status: {status}")

            # Alert messages for non-OK statuses
            if status == 'STOP':
                outputs.append(f"STOP PUMP {pump_id}")
            elif status == 'WARNING':
                outputs.append(f"WARNING PUMP {pump_id}")

            return outputs

        except (KeyError, TypeError, ValueError) as e:
            print(f"Error processing reading: {e}", file=sys.stderr)
            return []


def parse_line(line: str) -> Optional[dict]:
    """
    Parse and validate a JSON line from input stream.

    Args:
        line: Raw input string

    Returns:
        Parsed dict or None if invalid
    """
    line = line.strip()
    if not line:
        return None

    try:
        data = json.loads(line)
        if not isinstance(data, dict):
            raise ValueError("JSON root must be an object")
        return data
    except json.JSONDecodeError as e:
        print(f"JSON parse error: {e}", file=sys.stderr)
        return None


def main():
    """
    Main entry point.

    Reads JSONL from stdin, processes each reading,
    outputs status to stdout, errors to stderr.
    """
    system = TemperatureControlSystem()

    for line in sys.stdin:
        data = parse_line(line)
        if data is None:
            continue

        results = system.process_reading(data)
        for output in results:
            print(output)

        # Flush for real-time output in piping scenarios
        sys.stdout.flush()


if __name__ == "__main__":
    main()