import requests
import wave
import struct
import os

BACKEND = "http://127.0.0.1:8000"

def make_sine_wav(path, seconds=1, freq=440, rate=44100):
    import math
    n_frames = int(seconds * rate)
    amplitude = 16000
    with wave.open(path, 'wb') as wf:
        wf.setnchannels(1)
        wf.setsampwidth(2)
        wf.setframerate(rate)
        frames = []
        for i in range(n_frames):
            t = i / rate
            val = int(amplitude * math.sin(2 * math.pi * freq * t))
            frames.append(struct.pack('<h', val))
        wf.writeframes(b''.join(frames))


def test_embed_audio():
    tmp = 'tmp_test.wav'
    make_sine_wav(tmp)
    files = {
        'cover_file': open(tmp, 'rb'),
    }
    data = {
        'encryption_method': 'AES-256',
        'stego_method': 'LSB',
        'secret_text': 'hello audio'
    }
    r = requests.post(BACKEND + '/api/embed/audio', files={'cover_file': files['cover_file']}, data=data)
    print('Status', r.status_code)
    if r.status_code == 200:
        out = 'out_stego.wav'
        with open(out, 'wb') as f:
            f.write(r.content)
        print('Wrote', out, 'len=', os.path.getsize(out))

if __name__ == '__main__':
    test_embed_audio()
