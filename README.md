# Home Assistant Estate Exporter

This script exports a comprehensive snapshot of your Home Assistant instance including states, configuration, registries, services, events, integrations, and automations.

## Setup

1. **Create and activate virtual environment:**
   ```bash
   python3 -m venv venv
   source venv/bin/activate
   ```

2. **Install dependencies:**
   ```bash
   pip install -r requirements.txt
   ```

3. **Configure secrets:**
   - Copy the template: `cp secrets.json.template secrets.json`
   - Edit `secrets.json` with your Home Assistant details:
     ```json
     {
       "home_assistant": {
         "base_url": "http://your-ha-instance:8123",
         "token": "your_long_lived_access_token"
       }
     }
     ```
   - Or use the simple format (legacy support):
     ```json
     {
       "token": "your_long_lived_access_token"
     }
     ```

## Usage

Run the script:
```bash
source venv/bin/activate
python exporter.py
```

The script will create `home_assistant_estate.json` containing:
- API info and Home Assistant version
- Configuration
- All entity states
- Services and events
- Area, device, and entity registries
- Integration config entries
- Automation definitions (both runtime and YAML)

## Requirements

- Python 3.6+
- `requests` library
- `websocket-client` library
- Valid Home Assistant long-lived access token

## Notes

- The script uses both REST API and WebSocket API for comprehensive data collection
- Automation definitions are fetched using the same endpoints the HA UI uses
- All data is exported in a single JSON file for easy analysis or backup
