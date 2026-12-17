# Hackathon day checklist (10 minutes, the evening before)

1. **Start the app** (`scripts/start_app.ps1` on Windows) and sign in at http://localhost:8000.
2. **Check the setup**: `python -m tools.check_setup` should end without a red line.
3. **Models**: Pretrained models page. Every model you will use must say *local copy · offline* or *your folder · offline*. Use *Add local model...* -> *Browse...* to point to a model folder you already downloaded. Do not rely on the internet on the day (company or venue networks may block Hugging Face and Kaggle; never work around a block without IT's agreement).
4. **Data**: put the hackathon files in a dataset tagged *train* (labelled real/fake) and the files to be scored in a dataset tagged *test*.
5. **Train once now** on a small partial import (a few hundred files) to prove the whole chain works, then train on the full data on the day.
6. **Rehearse the Test run**: Test page -> choose the test dataset -> Run predictions. Open Results -> the run -> download the CSV report. `predictions.csv` (`filename,p_fake`) is on the Test page and in the run's Results page.
7. **Back up**: copy `models/`, `model_store/` and `server_data/` to a USB stick. To free disk space, delete models you do not need on the Pretrained models page (*Delete downloaded copy*) or use Assets and cleanup.
8. **Never** put passwords or tokens in files: use environment variables (see `.env.example`).

## Kaggle (if you use it)
Set `KAGGLE_API_TOKEN` before starting the app, then Settings → Data access → *Test the sign-in*. If kaggle.com is blocked on your network, do not try to get around it: use files you already have.
