# ToolTrack

ToolTrack is a Streamlit web-based inventory and monitoring system for mechanical engineering tools.

## Run locally

```bash
python3 -m pip install -r requirements.txt
streamlit run app.py
```

Demo administrator account:

- Username: `admin`
- Password: `admin123`

Tool inventory records receive a generated serial number (`TTK-000001` format)
when no serial or asset number is entered. Existing records without a serial
number are assigned one automatically when the app starts.