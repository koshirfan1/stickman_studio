from faster_whisper import WhisperModel

# English ke liye (chota model - tez download)
WhisperModel("tiny", device="cpu", compute_type="int8")

# Urdu / Hindi ke liye (agar chahiye to neeche ki line se # hata dein)
# WhisperModel("tiny", device="cpu", compute_type="int8")

print("Download complete")