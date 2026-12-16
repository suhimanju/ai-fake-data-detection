# Hackathon demo script (8 minutes)

**Before you go on stage:** app running, signed in as admin, one small labelled dataset and one test dataset already
added, model shown as *local copy · works offline*. Have `docs/architecture.png` open in a second tab.

| Time | Say | Do |
|---|---|---|
| 0:00 | "Fake media is easy to make and hard to check. Our app gives a probability that a video, image, audio clip or text is AI-generated, and shows why." | Home page |
| 0:45 | "One server, one API. The browser, a command-line client and Postman all use it." | Show `architecture.png` (10 seconds) |
| 1:15 | "Step 1: data. We upload a ZIP; the app unpacks it, labels real and fake from folder names and removes duplicates." | **Datasets** → open a dataset: counts per class |
| 2:00 | "Step 2: the model. It runs from a local copy, so no internet is needed." | **Pretrained models** → green *local copy* |
| 2:30 | "Step 3: train. The app checks everything first." | **Train** → tick dataset → show *Check before training* → **Start training** |
| 3:30 | "It sorts, measures every file, compares four algorithms with cross-validation and trains the best." | Progress steps. If short of time, open a pre-trained result |
| 4:15 | "Is it honest? Accuracy, ROC curve, confusion matrix, and a leakage check that no test file was seen in training." | **Results** → dashboard |
| 5:15 | "Step 4: test new files." | **Test** → run → **Prediction snapshots** gallery |
| 6:15 | "Every verdict has evidence: SHAP features, frames the model looked at, and the top three suspicious frames." | Click one snapshot → inspector |
| 7:00 | "Reports download as Word, PDF, PowerPoint, Excel or CSV — but only when you need them." | **Reports** (one click) |
| 7:30 | "Secure by design: roles, audit log, local-only by default; and you can clean up the app's own copies without touching your files." | **Assets and cleanup** |
| 7:50 | "Limits: it gives a probability, not proof; accuracy depends on training data like the test data." | Close |

## Likely questions

- **How does it decide?** Forensic measurements plus a pretrained-model fingerprint; four algorithms compared by cross-validation.
- **Can it be wrong?** Yes. The *uncertain* band (0.35–0.65) exists for that; robustness check shows effect of compression/noise.
- **Does it need internet?** No, once the model is a local copy.
- **Does it scale?** Several stateless servers share MongoDB and S3 behind nginx. Not load-tested here.
- **Is data private?** Local by default; deleting in the app never deletes your originals.

## If something goes wrong

Model says *needs repair*: press **Repair now** (or `pip install -U torch`). Training slow: choose *Partial set*.
Page stuck: Jobs page shows the log.
