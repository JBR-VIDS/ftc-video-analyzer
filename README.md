# FTC Video Analyzer

Three parts that work together:

| Part | Folder | What it does |
|---|---|---|
| **Desktop app** | `desktop/` (wraps `backend/` + `frontend/`) | Runs on the team laptop (Windows installer available): receives videos and **analyzes them automatically** |
| **Android recorder** | `recorder/` | Films matches with filming rules enforced, uploads them to the laptop over Wi-Fi, stops recording by itself |
| Backend + web UI | `backend/`, `frontend/` | The engine the desktop app runs; also usable on their own for development |

## Using it (the short version)

1. Install the desktop app, open it, type your **team number** once.
2. **Drag your match videos onto the Season page** (or copy them into the inbox folder shown there). Nothing else to fill in.
3. Come back in a few minutes: each match is tied to its official result, and the Season page shows how your team is **growing**.

**What it tracks per match** (about 25 numbers, all automatic): alliance and opponent score, margin, win; autonomous points (leave, park, hive); TeleOp points (hive, flower, garden); endgame park; tips; bonus ranking points; penalties given and received; fouls; and from your video: how busy the field was in autonomous, TeleOp and the last 30 s, seconds with nothing moving, camera steadiness, and hand-tagged scores if you add any. **Growth** compares the first half of your matches to the second half per metric (and the per-match trend), and only calls it "improving" or "declining" when the change is bigger than the match-to-match noise. Penalties going down counts as improving.
The season history also includes every official match your team played that you **didn't** film (from FTCScout), plus per-event rank, record and OPR.

## The automatic pipeline (no human steps after upload)

The moment a video arrives (from the phone, or uploaded in the app), the laptop analyzes it in the background. Nobody presses anything. Status shows on the dashboard ("Analyzing…" → "Analyzed"), and the match page and report show the results.

| Stage | What it does | Needs | Status |
|---|---|---|---|
| Check video | Decodes it; converts odd phone formats to H.264 | bundled ffmpeg | tested |
| **Official result** | Finds this exact match on [FTCScout](https://ftcscout.org) from the team number and *when the video was recorded* (Pixel file name or file timestamp), then pulls the real alliances, partners and scores with the auto/TeleOp/endgame breakdown. Fixes a wrongly entered alliance or match number from the recording time | internet | **tested live on 2 real matches** |
| **Match start** | Three independent clues, best first: (1) the **field clock read from the video** (RapidOCR, bundled), (2) the field **buzzers** in the audio, (3) the official start time. Reports all of them and warns if they disagree by more than 2 s. A person's manual start is never overwritten | any one of them | **tuned on 2 real matches**: clock, audio and official agreed within 0.5 s |
| **Field activity** | Heatmap and activity over time, with the phone's own shake subtracted out (footage is handheld), plus quiet stretches | nothing | tested on 2 real matches; plausible, not validated against hand counts |
| **Scores, livestream** | Reads the on-screen score: alliance scores and each change | Tesseract OCR | tested on a real BIOBUZZ stream (v0.3); compared with the official total when available |
| **Scores, phone footage** | Runs the goal model; detections at or above the season's `auto_accept_confidence` are counted automatically (marked `auto`), weaker ones stay as suggestions | a trained model | **no real model exists yet** |

Official **alliance** scores arrive automatically for any match on FTCScout. What the video adds, and what still has no source: *which robot* scored, made vs missed, cycle times.

**What is honestly NOT autonomous yet**
- **Counting scores from phone video needs a trained model, and none exists.** Training needs tagged matches (the manual tagging view still exists for that). Until a model is installed, phone matches get timing and activity but no score counts, and the report says so.
- The goal position comes from `default_goals` in the season config. It is empty, because the BIOBUZZ field geometry isn't in this repo. Fill it in (fractions of the frame for a correctly framed shot) or the model has nowhere to look.
- A model trained only on synthetic data is detected and its detections are **never** auto-counted.
- Timing was tuned on **two** recordings from one event, one phone (Pixel). Other phones, other fields' timer screens, or a recording where the clock isn't visible will lean on the audio and the official start time. If the timer font or layout differs a lot, check `backend/app/clock.py` first.
- The official lookup relies on the phone's clock (and the scorekeeper's) being roughly right. A recording time that's off by more than ~90 s falls back to the match number you typed.
- Activity is everything moving in view, spectators and referees included. It doesn't tell robots apart or say which one is yours; "quiet" isn't one robot's idle time.
- Scores from the official result and the livestream scoreboard are alliance totals, not credited to one robot.
- The Windows installer is built by the GitHub workflow; it has not been built or run on Windows in this session.

The manual tagging tools below still exist: use them to correct the automatic results and to create the training data a score model needs. Hand tags are marked `manual`. The database already has `source`, `confidence`, and `confirmed` fields, so auto-detected tags can be added in Stage 3 and kept separate from human-confirmed ones.

## What works

- Create matches (team number, match, alliance, competition) and upload video (MP4, MOV, WebM, M4V, MKV, up to 4 GB)
- Play the video with seeking, frame stepping, and speed control
- **Set match start**: pause on the frame where autonomous begins and press `O`. All times are then shown as match time, split into Autonomous / Transition / TeleOp.
- Tag actions with one keypress; fix them by changing type, moving to the playhead, or deleting
- Live stats: scored/attempts, success rate, cycle times, untagged time
- Report page: period breakdown, cycle-time chart, timeline, untagged stretches, full tag list, plus Print/PDF, CSV, and JSON export
- Team page: trends across matches and consistency (average ± spread)
- Export all data as one JSON file (sidebar link)

## Setup

You need **Python 3.11+**, **Node.js 22.12+** (get the LTS from nodejs.org), and **Git**. ffmpeg is bundled via pip (`imageio-ffmpeg`).

### 1. Backend (terminal 1)

```bash
cd backend
python -m venv .venv
# Windows:      .venv\Scripts\activate
# macOS/Linux:  source .venv/bin/activate
pip install -r requirements.txt
uvicorn app.main:app --reload
```

Check it's running: open http://127.0.0.1:8000/docs and you'll see the API.

### 2. Frontend (terminal 2)

```bash
cd frontend
npm install
npm run dev
```

Open **http://localhost:5173**. Leave both terminals running while you work.

### One-terminal mode (optional)

Once you're not editing the frontend: run `npm run build` in `frontend/` once. After that, the backend serves the whole app at http://127.0.0.1:8000.

### Run the tests

```bash
cd backend
pytest
```

## Desktop app (team laptop)

### Run it from source (easiest while developing)

```bash
cd frontend && npm install && npm run build && cd ..
pip install -r desktop/requirements-desktop.txt     # inside your backend venv
python desktop/launcher.py
```

A native window opens with the dashboard. The app also listens on the local network so the phone can upload. Other devices can only reach the phone upload route, and only with the pairing code; your dashboard and data aren't reachable from the network.

### Downloadable installers (built by GitHub)

`.github/workflows/build-desktop.yml` builds the app on GitHub's own Windows, Mac, and Linux machines, so you don't need one of each.

1. Push this project to a GitHub repo.
2. For a test build: **Actions** tab → *Build desktop app* → **Run workflow**. When it finishes, download the files under **Artifacts**.
3. To publish a version people can download:
   ```bash
   git tag v0.2.0
   git push origin v0.2.0
   ```
   This creates a **Release** page with these files attached:

| Computer | File |
|---|---|
| Windows 10/11 | `FTC-Video-Analyzer-Setup-0.2.0.exe`: installer with Start-menu and desktop shortcuts, no admin password needed |
| Windows (no install) | `...-windows-portable.zip` |
| Mac with Apple chip (M1 or newer) | `...-mac-apple-silicon.zip` |
| Linux | `...-linux-x64.tar.gz` |

The workflow runs the backend tests first, so a broken build never reaches the Release page. The version number comes from the tag.

**Unsigned app warnings.** The app isn't code-signed (that costs about $100/year from Apple and about $200+/year for a Windows certificate), so the first launch warns:
- Windows: "Windows protected your PC" → **More info** → **Run anyway**
- Mac: right-click → **Open** → **Open**. On newer macOS, open it once, then go to System Settings → Privacy & Security → **Open Anyway**.

**Not covered yet:** Intel Macs (built only for Apple chips) and Windows on ARM.

### Build it on a Windows PC (no GitHub needed)

On a Windows computer with Python 3.11+ and Node.js 22+ installed, double-click **`desktop\build-windows.bat`**. It builds the web UI, installs the Python packages into a `.venv`, packages the app, and, if [Inno Setup 6](https://jrsoftware.org/isinfo.php) is installed, makes `desktop\Output\FTC-Video-Analyzer-Setup-0.2.0.exe`. Without Inno Setup you still get the app at `desktop\dist\FTC Video Analyzer\FTC Video Analyzer.exe`.

### Build an installer yourself (other OSes)

Build on the OS you want to ship for (PyInstaller can't cross-compile):

```bash
cd frontend && npm run build && cd ../desktop
pip install -r requirements-desktop.txt
pyinstaller ftc_analyzer.spec --noconfirm
# Windows only, for the installer (needs Inno Setup 6):
"C:\Program Files (x86)\Inno Setup 6\ISCC.exe" /DAppVersion=0.2.0 installer.iss
```

### Where the app keeps things

- Videos, database, pairing code, and `app.log` are in your user app-data folder: Windows `%APPDATA%\FTC Video Analyzer`, Mac `~/Library/Application Support/FTC Video Analyzer`. Uninstalling or updating the app never deletes them.
- The first time it runs, Windows Firewall asks about network access. Allow **Private networks**, or the phone can't connect.

## Android recorder (phone)

### Try it on your phone today (free, no build needed)

1. Install **Expo Go** from the Play Store.
2. On your computer:
   ```bash
   cd recorder
   npm install
   npx expo start
   ```
3. Scan the QR code in the terminal with Expo Go. The app opens on your phone and reloads every time you save a file.

### Install it as a real app (APK)

```bash
cd recorder
npx eas-cli@latest build -p android --profile preview
```

This builds in Expo's cloud (needs a free Expo account) and gives you a link to an `.apk`. Open the link on the phone to install it. The Play Store isn't needed for team use.

### Using it at a competition

1. **Network:** the phone and laptop must be on the same network. Venue Wi-Fi usually blocks devices from talking to each other, so the reliable setup is **the phone's hotspot, with the laptop connected to it**. Uploads over a hotspot stay local and don't use mobile data.
2. **Pair once:** laptop app → *Phone recorder* → scan the QR code from the phone app.
3. **Each match:** *Record a match* → enter team number, match, and alliance (the match number auto-increments) → frame the whole field inside the corner guides → record → stop after the match.
4. The video uploads automatically when the laptop is reachable. If it isn't, it waits on the phone and you can retry later. Retries never create duplicates.
5. The phone's gyroscope watches for movement during recording. If it moves for more than about a second, the match is flagged on the laptop as a poor fit for automatic analysis.

**Stopping:** recording stops by itself at 4:00 (a match is about 2:38), so nobody has to be at the phone at the buzzer. The laptop finds the real start in the audio.

## AI score detection

Two ways the app finds scores for you. Both create **unconfirmed** tags (`AI ?` / `board ?`) that you confirm with **Enter** (or *Confirm all*) or delete with **Backspace**. Unconfirmed tags never count in stats.

### 1. Read the livestream scoreboard (works now, no training)

For recordings of the official stream with the standard score overlay:
1. Upload the recording as a match. Set the team and alliance you're analyzing.
2. Click **Read livestream scoreboard**. It reads both scores and the clock twice a second (about a minute per match).
3. Each time your alliance's score goes up, a tag appears with a note like "Blue alliance 28 → 35 (+7) at 0:36". Confirm the ones your robot scored.

Needs free **Tesseract OCR**: on Windows install it from github.com/UB-Mannheim/tesseract/wiki, on Mac run `brew install tesseract`. If the overlay can't be read reliably (other overlay layouts, cropped video), the app says so instead of guessing.

### 2. Train your own goal-watching model (for phone footage)

The model watches only the goal: you mark it once per video by clicking **Mark goal** and dragging a box. Then it looks at 0.8-second clips and outputs how likely it is that a ball just went in.

1. **Collect:** film and fully tag matches (every score **and** miss), mark the goal, and tick **"Every scoring attempt tagged"**. The **AI detection** page tracks progress toward about 20 matches and 300 scores.
2. **Train** on any computer with Python (a GPU or free Google Colab is faster):
   ```bash
   pip install -r ml/requirements-ml.txt
   python ml/export_dataset.py --data-dir "<your app data folder>"
   python ml/train.py
   ```
   Training holds back about a quarter of the matches entirely and reports results on them: **precision** (how many detections were real) and **recall** (how many real scores it found). That's the only number to trust.
3. **Install** `ml/models/score_detector.onnx` on the AI detection page, then click **Auto-detect scores** on any match.
4. Confirmed AI tags become training data for the next, better model.

**Proof the pipeline works:** `python ml/make_synthetic.py --data-dir /tmp/synth` generates labelled fake matches (goal, robots blocking it, missed shots off the rim, balls rolling past, camera noise, human tagging delay). Trained on 12 of them, the model found 58 of 58 scores in the 4 held-out matches with 1 false alarm. **That says nothing about real footage.** Real BIOBUZZ video is harder, and the app labels a synthetic-trained model with a warning everywhere it appears.

**Known limits:** it knows a ball went *into the goal*, not which robot shot it. Footage where the camera moves or zooms won't work. Expect the first real model to be noticeably worse than the synthetic numbers.

## How to tag a match

1. **New match**: fill in the form and pick the video.
2. Scrub to the instant autonomous starts and press **O** (or click *Set match start here*).
3. Play the video. Press a key the moment each action happens:

| Key | Action | | Key | Video control |
|---|---|---|---|---|
| `I` | Intake pollen | | `Space` / `K` | Play / pause |
| `S` | Scored | | `←` `→` | Back / forward 1 s (Shift: 5 s) |
| `M` | Missed shot | | `J` / `L` | Back / forward 5 s |
| `D` | Defense | | `,` `.` | One frame back / forward |
| `E` | Endgame action | | `O` | Set match start here |
| `F` | Penalty / foul | | `Backspace` | Delete selected tag (or the last one) |

Tip: tag at 0.5× speed the first few times. Click any tag or timeline marker to jump the video to it.

## The season config: fix this before trusting any numbers

`backend/seasons/biobuzz-2026.json` defines the match periods, the action types, their shortcut keys, and point values. **The period times and action list are placeholders.** Open the BIOBUZZ Competition Manual and:

- Set each period's `start` / `end` in seconds
- Add, remove, or rename action types to match how the game is actually played (each needs a unique one-letter `shortcut`; `space , . k j l o` are reserved)
- Set `points` for each action type if you want estimated points (leave `null` and points are hidden)
- Set `"verified": true` once checked (this removes the warning banner)

Restart the backend after editing. For a new season, copy the file, give it a new `key`, and edit it. Old matches keep their original season's rules.

## How the numbers are defined

- **Attempt**: any action with `"attempt": true` (by default, Scored and Missed shot)
- **Success rate**: successful attempts ÷ attempts
- **Cycle time**: time between consecutive scoring attempts within the same period. The gap across the transition period is not counted as a cycle. If intake-to-score would be a more useful definition for this game, change `stats.py` and its tests.
- **Untagged time**: stretches longer than `inactivity_threshold_s` (default 8 s) with no tags, inside Autonomous and TeleOp. **This measures gaps in tagging, not proof the robot was idle.** Real idle detection needs Stage 3 tracking.
- Tags outside the match window, and unconfirmed auto tags, are excluded and listed in the warnings.

## Project layout

```
.github/workflows/
  build-desktop.yml builds Windows/Mac/Linux apps on GitHub, publishes Releases
ml/                 AI training (needs PyTorch; the app itself doesn't)
  export_dataset.py tagged matches -> training data
  train.py          trains, tests on held-out matches, exports .onnx
  make_synthetic.py fake labelled matches for testing the pipeline
desktop/
  launcher.py       starts the server + native window (pywebview)
  ftc_analyzer.spec PyInstaller recipe for .exe / .app
  installer.iss     Windows installer (Inno Setup)
  assets/           app icon
recorder/           Android app (Expo / React Native)
  App.js            screens + upload queue
  src/screens/      Home, Pair (QR scan), Details, Record (camera + motion check)
  src/laptop.js     pairing, connection check, uploads
  src/storage.js    saved pairing, upload queue, video files on the phone
backend/
  app/phone.py      phone pairing code, network guard, phone upload route
  app/vision.py     video -> model input, model output -> events (shared with ml/)
  app/detect.py     runs the installed model, review queue (confirm/reject)
  app/scoreboard.py reads the livestream score overlay
  app/main.py       FastAPI app; serves the built frontend if it exists
  app/api.py        all API routes (matches, video, actions, stats, exports, teams)
  app/models.py     database tables + request/response schemas
  app/stats.py      the statistics engine (pure functions, unit-tested)
  app/seasons.py    loads and validates season configs
  seasons/          one JSON file per FTC game
  tests/            pytest: stats, API, phone pairing/upload/network rules
  data/             YOUR database and videos (created on first run, never committed)
frontend/
  src/pages/        Dashboard, NewMatch, MatchWorkspace (tagging), Report, Team
  src/components/   Timeline, Charts, shared tiles/badges
  src/api.js        every call to the backend
```

## Privacy and data

- Everything stays on your computer in `backend/data/` (it's git-ignored, so videos never end up on GitHub).
- Teams are identified by number only. Don't put student names in notes.
- Only analyze footage you have permission to use.
- To use PostgreSQL later, set the `DATABASE_URL` environment variable. Before real users depend on it, add Alembic migrations (right now tables are created automatically, and changing a model means deleting `data/app.db`).

## Recoil 16311 tab

The **Recoil 16311** tab compiles the whole BIOBUZZ season for the team: record, average and best scores, auto/TeleOp/endgame breakdown, trend chart, per-event stats (rank, OPR), alliance partners and opponents, and a row for every played match with its official numbers. Matches that have a recording also show what the video analysis found (live score at the end of auto and at the buzzer). **Download all data (CSV)** exports the lot. Official data covers every match, but video analysis only exists for matches you've uploaded; the tab lists which matches still have no recording.

## Claude key and live analysis

- **Claude API key (optional).** Paste it in Settings. The scoreboard is still read by OCR on your laptop; with a key, two small crops of the scoreboard screen (end of auto and the last reading, never whole frames or people) are also sent to Claude, and any disagreement becomes a warning on the match. The key is stored only in the app's local settings file and is never sent back to the browser. It needs internet at the laptop and costs a few cents per match at most.
- **Live analysis.** `POST /api/live/{match_id}/frame` takes one JPEG about once a second and updates the live view (clock, red/blue score, scoring events) within a second or two; `POST /api/live/{match_id}/finish` ends it. `python tools/simulate_live.py MATCH_ID video.mp4` replays a recording into a running app as if it were being filmed (tested on a real clip: no dropped frames at 1x). **The phone recorder does not stream frames yet**, so live analysis currently runs from the simulator or any client that posts frames. The finished video still gets the full offline analysis.

## Known limitations

- **iPhone HEVC `.mov` files won't play in Chrome.** Convert first:
  `ffmpeg -i input.mov -c:v libx264 -preset veryfast -crf 23 -c:a aac output.mp4`
- Browser seeking is accurate to about a frame, not guaranteed frame-exact.
- One robot per Match row. Analyzing all 4 robots means 4 rows sharing a video (upload it once per row for now).
- No user accounts: it's a single-user local app. Accounts come in Stage 5, when other teams use a hosted version.
- **Scores from phone video:** if the field scoreboard is in frame, the app reads the live red/blue totals off it (alliance level, never per robot). On real1 it matched the screen exactly: 16/26 at the end of auto and 56/46 at the buzzer. The official total (75/57) is higher because the field adds end-of-match scoring and penalties after the buzzer, so the app reports the live score and the official total separately. Per-robot scoring and made/missed need a trained model (see above).
- Tuned on three recordings from one phone at one event. Other phones/venues may need the timing constants adjusted.
- The Android recorder bundles cleanly (`expo export`) but has not been run on a device in this environment.

## Roadmap to automatic analysis

The recorder exists so this becomes possible. In order:

1. ~~Match timing from audio~~ **Built**, needs tuning on real recordings.
2. **Official scores.** Pull exact auto/TeleOp alliance scores from FIRST's FTC Events API.
3. ~~Score detection~~ **Built:** scoreboard reading (livestreams) + trainable goal model (needs real data).
4. **Robot detection + tracking.** Label frames from recorder footage, train a detector, and track all four robots. That yields movement heatmaps, real idle time, time in zones, and defense.
5. **Event estimates.** Cycle estimates from zone visits, and a per-robot share of alliance points, all marked `auto` with confidence.
6. **Made vs. missed per robot from phone video:** only if testing proves it's reliable.

Every automatic number gets checked against hand-tagged matches before anyone trusts it.
