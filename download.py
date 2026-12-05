from faster_whisper import WhisperModel

# English ke liye
WhisperModel("large-v3-turbo", device="cpu", compute_type="int8")

# Urdu / Hindi ke liye (agar chahiye to neeche ki line se # hata dein)
# WhisperModel("large-v3", device="cpu", compute_type="int8")

print("Download complete")