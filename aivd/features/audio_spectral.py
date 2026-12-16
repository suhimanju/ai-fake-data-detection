"""
Audio evidence for synthetic speech (text-to-speech, voice cloning).
Vocoders often cut off high frequencies, produce unnaturally flat or smooth spectra,
and leave very regular energy and pauses.
"""
import numpy as np

from .base import FeatureExtractor, mean, register, std


@register
class AudioSpectral(FeatureExtractor):
    name = "audio_spectral"
    modalities = ("audio",)
    FEATURES = {
        "aud_sample_rate": ("Sample rate (Hz)", "File property", "TTS systems often output 16, 22.05 or 24 kHz"),
        "aud_duration_s": ("Duration (s)", "File property", "Length of the clip analysed"),
        "aud_centroid_mean": ("Spectral centroid", "Audio spectrum", "Where the sound's energy is centred"),
        "aud_centroid_std": ("Centroid variation", "Audio spectrum", "Natural speech moves around more"),
        "aud_bandwidth_mean": ("Spectral bandwidth", "Audio spectrum", "How spread out the frequencies are"),
        "aud_rolloff_mean": ("Spectral roll-off (85%)", "Audio spectrum", "Frequency below which most energy sits; vocoders often cut highs"),
        "aud_flatness_mean": ("Spectral flatness", "Audio spectrum", "Noise-like vs tonal; synthetic audio is often too smooth"),
        "aud_hf_ratio": ("Energy above 7 kHz", "Audio spectrum", "Real microphones capture breath and room noise up high"),
        "aud_zcr_mean": ("Zero-crossing rate", "Audio spectrum", "Rough measure of noisiness and sibilance"),
        "aud_rms_std": ("Loudness variation", "Audio rhythm", "Natural speech has uneven loudness"),
        "aud_silence_ratio": ("Share of near-silence", "Audio rhythm", "Pauses; TTS pauses are very regular or absent"),
        "aud_floor_db": ("Noise floor (dB)", "Audio rhythm", "Real recordings have room noise; synthetic silence is digital silence"),
        "aud_spec_flux_mean": ("Spectral flux", "Audio rhythm", "How fast the spectrum changes"),
    }

    def extract(self, ctx):
        f, t, mag = ctx.spectrogram
        p = mag ** 2 + 1e-12
        tot = p.sum(axis=0)
        centroid = (f[:, None] * p).sum(axis=0) / tot
        bw = np.sqrt(((f[:, None] - centroid) ** 2 * p).sum(axis=0) / tot)
        cum = np.cumsum(p, axis=0) / tot
        rolloff = f[np.argmax(cum >= 0.85, axis=0)]
        flat = np.exp(np.mean(np.log(p), axis=0)) / np.mean(p, axis=0)
        hf = p[f > 7000].sum() / p.sum() if f.max() > 7000 else 0.0
        w = ctx.wave
        frame = max(1, int(ctx.sr * 0.025))
        n = len(w) // frame
        fr = w[: n * frame].reshape(n, frame) if n else w.reshape(1, -1)
        rms = np.sqrt((fr ** 2).mean(axis=1)) + 1e-9
        zcr = (np.abs(np.diff(np.sign(fr), axis=1)) > 0).mean(axis=1)
        db = 20 * np.log10(rms)
        flux = np.sqrt((np.diff(mag, axis=1) ** 2).sum(axis=0)) if mag.shape[1] > 1 else np.zeros(1)
        return {"aud_sample_rate": ctx.sr, "aud_duration_s": ctx.meta["duration_s"],
                "aud_centroid_mean": mean(centroid), "aud_centroid_std": std(centroid),
                "aud_bandwidth_mean": mean(bw), "aud_rolloff_mean": mean(rolloff),
                "aud_flatness_mean": mean(flat), "aud_hf_ratio": float(hf), "aud_zcr_mean": mean(zcr),
                "aud_rms_std": std(db), "aud_silence_ratio": float((db < db.max() - 40).mean()),
                "aud_floor_db": float(np.percentile(db, 5)), "aud_spec_flux_mean": mean(flux)}
