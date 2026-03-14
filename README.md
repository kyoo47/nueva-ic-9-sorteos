# OCR-BOT

## Install
```
py -3.12 -m venv .venv
.venv\Scripts\Activate.ps1
pip install -r requirements.txt
python -m playwright install msedge
```

Requires Tesseract at: `C:\Program Files\Tesseract-OCR\tesseract.exe`

## Run
```
py site\scheduler.py         # draw scheduler
py states_controller.py      # API for states controller
open site\index.html         # main page
open site\remote_states.htm  # controller UI
```
