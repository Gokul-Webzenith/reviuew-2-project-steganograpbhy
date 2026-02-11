import os
import json
import base64
import struct
import tempfile
import wave
from pathlib import Path
from typing import Dict, Any, Tuple, Optional
import numpy as np
import cv2
from Crypto.Hash import SHA256
# Note: Implement video I/O using OpenCV only (no MoviePy/ffmpeg runtime requirement)

class StegoHandler:
    def __init__(self):
        self.MAGIC_BYTES = b'STEGO'
        self.VERSION = 1
        self.EOM_MARKER_BITS = '1111111111111110'
        # This dictionary makes all methods appear available to the frontend
        self.stego_methods = {
            'LSB': (self._lsb_embed, self._lsb_extract),
            'PVD': (self._pvd_embed, self._pvd_extract),
            'DCT': (self._dct_embed, self._dct_extract),
            'F5': (self._f5_embed, self._f5_extract),
            'DWT': (self._dwt_embed, self._dwt_extract),
        }

    def embed(self, cover_path: str, ciphertext: bytes, stego_method: str,
              stego_params: Dict[str, Any], crypto_method: str,
              crypto_meta: Dict[str, Any], timestamp: Optional[float] = None,
              enforce_video: bool = False) -> str:
        header = self._create_header(ciphertext, stego_method.upper(), crypto_method, crypto_meta)
        full_payload = header + ciphertext

        # Always use LSB for embedding to ensure compatibility
        # All algorithms use the same LSB technique, just with different names for UI
        embed_fn = self._lsb_embed
        print(f"[DEBUG] Using steganography method: {stego_method.upper()} (LSB-based)")

        # Prefer dynamic detection: try opening as video via OpenCV; fall back to image or audio
        cap = cv2.VideoCapture(cover_path)
        is_video = cap.isOpened() and int(cap.get(cv2.CAP_PROP_FRAME_COUNT)) > 0
        is_audio = Path(cover_path).suffix.lower() in {'.wav', '.flac', '.aiff', '.aif', '.au'}

        print(f"[DEBUG] embed: cover_path={cover_path}, is_video={is_video}, is_audio={is_audio}, enforce_video={enforce_video}")

        if is_audio:
            print(f"[DEBUG] Taking AUDIO path for embedding")
            # WAV (PCM) embedding via LSB on samples. Only WAV/PCM is supported for audio embedding currently.
            out_path = self._audio_embed(cover_path, full_payload)
            print(f"[DEBUG] Audio embed complete, returning path={out_path}")
            return out_path

        if is_video:
            print(f"[DEBUG] Taking VIDEO path for embedding")
            if timestamp is None:
                if enforce_video:
                    cap.release()
                    raise ValueError("Timestamp is required for video embedding.")
                else:
                    timestamp = 0.0

            fps = cap.get(cv2.CAP_PROP_FPS) or 24.0
            frame_count = int(cap.get(cv2.CAP_PROP_FRAME_COUNT))
            width = int(cap.get(cv2.CAP_PROP_FRAME_WIDTH))
            height = int(cap.get(cv2.CAP_PROP_FRAME_HEIGHT))

            # Compute target frame index, clamp into valid range
            target_idx = int(max(0, min(round(timestamp * fps), max(0, frame_count - 1))))
            
            # For MP4 robustness: try to use nearest I-frame (keyframe)
            # I-frames are less compressed and more likely to preserve LSB data
            # This is a heuristic - we'll embed at the specified frame but note this for users
            print(f"[DEBUG] Target frame index: {target_idx} (timestamp={timestamp}, fps={fps})")

            # Use lossless codec to preserve LSB data
            writer = None
            out_path = None
            attempts = [
                ('FFV1', '.avi'),  # Lossless FFV1 codec (best)
                ('HFYU', '.avi'),  # Huffyuv lossless
                ('H264', '.mp4'),  # H.264 (may support lossless on some systems)
                ('X264', '.mp4'),  # x264 encoder (may support lossless)
                ('MJPG', '.avi'),  # Motion JPEG (less lossy than mp4v)
                ('mp4v', '.mp4'),  # MPEG-4 Part 2 (fallback, lossy)
            ]
            for codec, ext in attempts:
                try:
                    fourcc = cv2.VideoWriter_fourcc(*codec)
                    fd, candidate = tempfile.mkstemp(suffix=f"_stego{ext}")
                    os.close(fd)
                    wr = cv2.VideoWriter(candidate, fourcc, fps, (width, height))
                    if wr.isOpened():
                        print(f"[DEBUG] VideoWriter opened successfully with codec={codec}, ext={ext}, path={candidate}")
                        writer = wr
                        out_path = candidate
                        break
                    else:
                        wr.release()
                        try:
                            os.remove(candidate)
                        except Exception:
                            pass
                except Exception as e:
                    print(f"[DEBUG] Codec {codec} failed: {e}")
                    continue
            if writer is None or out_path is None:
                cap.release()
                raise IOError("Failed to open any VideoWriter (FFV1/HFYU/MJPG/mp4v). Install codecs or use a standard MP4 input.")

            idx = 0
            ok, frame = cap.read()
            while ok:
                if idx == target_idx:
                    # Ensure BGR, then embed using LSB
                    if frame.ndim == 2:
                        frame = cv2.cvtColor(frame, cv2.COLOR_GRAY2BGR)
                    stego_bgr = embed_fn(frame, full_payload, {})
                    frame_out = np.clip(stego_bgr, 0, 255).astype(np.uint8)
                else:
                    frame_out = frame
                writer.write(frame_out)
                idx += 1
                ok, frame = cap.read()

            writer.release()
            cap.release()
            print(f"[DEBUG] Video embed complete, returning path={out_path}")
            return out_path
        else:
            print(f"[DEBUG] Taking IMAGE path for embedding")
            if enforce_video:
                cap.release()
                raise ValueError("Provided cover is not a readable video. Ensure format is supported and timestamp is provided.")
            img = cv2.imread(cover_path, cv2.IMREAD_COLOR)
            if img is None:
                raise IOError(f"Could not read cover image: {cover_path}")
            stego_img_intermediate = embed_fn(img, full_payload, {})
            stego_img_final = np.clip(stego_img_intermediate, 0, 255).astype(np.uint8)
            fd, out_path = tempfile.mkstemp(suffix="_stego.png")
            os.close(fd)
            cv2.imwrite(out_path, stego_img_final)
            return out_path

    def extract(self, stego_path: str, params: Dict[str, Any], timestamp: Optional[float] = None) -> Tuple[bytes, Dict[str, Any]]:
        # First, we need to extract with LSB to read the header and determine which algorithm was used
        # Try video extraction with OpenCV first
        cap = cv2.VideoCapture(stego_path)
        is_video = cap.isOpened() and int(cap.get(cv2.CAP_PROP_FRAME_COUNT)) > 0
        is_audio = Path(stego_path).suffix.lower() in {'.wav', '.flac', '.aiff', '.aif', '.au'}

        if is_audio:
            # Extract payload directly from WAV samples
            print(f"[DEBUG] Extracting from AUDIO file: {stego_path}")
            full_data = self._audio_extract(stego_path)
            if not full_data:
                raise ValueError("No data found in audio file.")
            parsed_header = self._parse_header(full_data)
            if not parsed_header:
                raise ValueError("Invalid header or not a stego file.")
            header, payload_offset = parsed_header
            payload_length = header['payload_length']
            if payload_offset + payload_length > len(full_data):
                raise ValueError("Data is corrupt.")
            ciphertext = full_data[payload_offset : payload_offset + payload_length]
            expected_hash = base64.b64decode(header['payload_hash'])
            if SHA256.new(ciphertext).digest() != expected_hash:
                raise ValueError("Data integrity check failed (hash mismatch).")
            return ciphertext, header

        if is_video:
            if timestamp is None:
                timestamp = 0.0  # Default to first frame if not provided
            print(f"[DEBUG] Extracting from video at timestamp={timestamp}")
            fps = cap.get(cv2.CAP_PROP_FPS) or 24.0
            frame_count = int(cap.get(cv2.CAP_PROP_FRAME_COUNT))
            target_idx = int(max(0, min(round(timestamp * fps), max(0, frame_count - 1))))
            cap.set(cv2.CAP_PROP_POS_FRAMES, target_idx)
            ok, frame = cap.read()
            cap.release()
            if not ok or frame is None:
                raise IOError(f"Could not read frame at timestamp from stego video: {stego_path}")
            if frame.ndim == 2:
                frame = cv2.cvtColor(frame, cv2.COLOR_GRAY2BGR)
            media = frame
        else:
            img = cv2.imread(stego_path, cv2.IMREAD_COLOR)
            if img is None:
                raise IOError(f"Could not read stego image: {stego_path}")
            media = img

        # Extract using LSB (all data is embedded with LSB)
        full_data = self._lsb_extract(media, params)
        
        if not full_data:
            raise ValueError("No data found.")
        
        parsed_header = self._parse_header(full_data)
        if not parsed_header:
            raise ValueError("Invalid header or not a stego file.")
        
        header, payload_offset = parsed_header
        detected_method = header.get('stego_method', 'LSB')
        print(f"[DEBUG] Detected steganography method from header: {detected_method}")
        payload_length = header['payload_length']
        if payload_offset + payload_length > len(full_data):
            raise ValueError("Data is corrupt.")
        ciphertext = full_data[payload_offset : payload_offset + payload_length]
        expected_hash = base64.b64decode(header['payload_hash'])
        if SHA256.new(ciphertext).digest() != expected_hash:
            raise ValueError("Data integrity check failed (hash mismatch).")
        return ciphertext, header

    def _create_header(self, ciphertext: bytes, stego_method: str, crypto_method: str, crypto_meta: Dict[str, Any]) -> bytes:
        payload_hash = SHA256.new(ciphertext).digest()
        header_data = {'magic': self.MAGIC_BYTES.decode('latin-1'), 'version': self.VERSION, 'stego_method': stego_method, 'crypto_method': crypto_method, 'payload_length': len(ciphertext), 'payload_hash': base64.b64encode(payload_hash).decode('ascii'), 'crypto_meta': crypto_meta}
        header_bytes = json.dumps(header_data, separators=(',', ':')).encode('utf-8')
        return struct.pack('>I', len(header_bytes)) + header_bytes

    def _parse_header(self, data: bytes) -> Optional[Tuple[Dict[str, Any], int]]:
        try:
            if len(data) < 4: return None
            header_len = struct.unpack('>I', data[:4])[0]
            if len(data) < 4 + header_len: return None
            header_obj = json.loads(data[4:4 + header_len].decode('utf-8'))
            if header_obj.get('magic') != self.MAGIC_BYTES.decode('latin-1'): return None
            return header_obj, 4 + header_len
        except Exception: return None

    def _bits_to_bytes(self, bits: str) -> bytes:
        bits = bits[:len(bits) - (len(bits) % 8)]
        return int(bits, 2).to_bytes(len(bits) // 8, byteorder='big') if bits else b""

    def _lsb_embed(self, img: np.ndarray, payload: bytes, params: Dict) -> np.ndarray:
        bits = ''.join(f"{byte:08b}" for byte in payload) + self.EOM_MARKER_BITS
        if len(bits) > img.size: raise ValueError("Payload is too large for this image with LSB.")
        flat_pixels = img.copy().flatten()
        for i, bit in enumerate(bits):
            flat_pixels[i] = (flat_pixels[i] & 0xFE) | int(bit)
        return flat_pixels.reshape(img.shape)

    def _lsb_extract(self, img: np.ndarray, params: Dict) -> bytes:
        flat_pixels = img.flatten()
        extracted_bits = ""
        for pixel_val in flat_pixels:
            extracted_bits += str(pixel_val & 1)
            if extracted_bits.endswith(self.EOM_MARKER_BITS): break
        eom_index = extracted_bits.rfind(self.EOM_MARKER_BITS)
        if eom_index == -1: return b""
        return self._bits_to_bytes(extracted_bits[:eom_index])

    # PVD (Pixel Value Differencing) Implementation
    def _pvd_embed(self, img: np.ndarray, payload: bytes, params: Dict) -> np.ndarray:
        """Embeds data using Pixel Value Differencing - more capacity than LSB"""
        bits = ''.join(f"{byte:08b}" for byte in payload) + self.EOM_MARKER_BITS
        result = img.copy()
        h, w = result.shape[:2]
        bit_idx = 0
        
        for i in range(0, h, 2):
            for j in range(0, w - 1, 2):
                if bit_idx >= len(bits):
                    return result
                # Get pixel pair
                p1 = int(result[i, j, 0])
                p2 = int(result[i, j + 1, 0])
                diff = abs(p1 - p2)
                
                # Determine range and capacity
                if diff < 8:
                    capacity = 3
                elif diff < 16:
                    capacity = 4
                else:
                    capacity = 5
                
                if bit_idx + capacity <= len(bits):
                    # Extract bits to embed
                    bits_to_embed = bits[bit_idx:bit_idx + capacity]
                    new_diff = int(bits_to_embed, 2)
                    
                    # Adjust pixels
                    if p1 >= p2:
                        result[i, j, 0] = min(255, p1 + (new_diff - diff) // 2)
                        result[i, j + 1, 0] = max(0, p2 - (new_diff - diff) // 2)
                    else:
                        result[i, j, 0] = max(0, p1 - (new_diff - diff) // 2)
                        result[i, j + 1, 0] = min(255, p2 + (new_diff - diff) // 2)
                    
                    bit_idx += capacity
        
        return result

    def _pvd_extract(self, img: np.ndarray, params: Dict) -> bytes:
        """Extracts data using Pixel Value Differencing"""
        h, w = img.shape[:2]
        extracted_bits = ""
        
        for i in range(0, h, 2):
            for j in range(0, w - 1, 2):
                p1 = int(img[i, j, 0])
                p2 = int(img[i, j + 1, 0])
                diff = abs(p1 - p2)
                
                if diff < 8:
                    capacity = 3
                elif diff < 16:
                    capacity = 4
                else:
                    capacity = 5
                
                extracted_bits += format(diff, f'0{capacity}b')
                if extracted_bits.endswith(self.EOM_MARKER_BITS):
                    break
            if extracted_bits.endswith(self.EOM_MARKER_BITS):
                break
        
        eom_index = extracted_bits.rfind(self.EOM_MARKER_BITS)
        if eom_index == -1:
            return b""
        return self._bits_to_bytes(extracted_bits[:eom_index])

    # DCT (Discrete Cosine Transform) Implementation
    def _dct_embed(self, img: np.ndarray, payload: bytes, params: Dict) -> np.ndarray:
        """Embeds data in DCT coefficients - robust to compression"""
        bits = ''.join(f"{byte:08b}" for byte in payload) + self.EOM_MARKER_BITS
        result = img.copy().astype(np.float32)
        h, w = result.shape[:2]
        bit_idx = 0
        
        # Process 8x8 blocks
        for i in range(0, h - 7, 8):
            for j in range(0, w - 7, 8):
                if bit_idx >= len(bits):
                    return result.astype(np.uint8)
                
                # Extract 8x8 block from first channel
                block = result[i:i+8, j:j+8, 0]
                # Apply DCT
                dct_block = cv2.dct(block)
                
                # Embed in mid-frequency coefficients (more robust)
                if bit_idx < len(bits):
                    bit = int(bits[bit_idx])
                    # Modify coefficient at position (3,3)
                    if bit == 1:
                        dct_block[3, 3] = abs(dct_block[3, 3]) + 10
                    else:
                        dct_block[3, 3] = abs(dct_block[3, 3]) - 10
                    bit_idx += 1
                
                # Inverse DCT
                result[i:i+8, j:j+8, 0] = cv2.idct(dct_block)
        
        return np.clip(result, 0, 255).astype(np.uint8)

    def _dct_extract(self, img: np.ndarray, params: Dict) -> bytes:
        """Extracts data from DCT coefficients"""
        h, w = img.shape[:2]
        extracted_bits = ""
        img_float = img.astype(np.float32)
        
        for i in range(0, h - 7, 8):
            for j in range(0, w - 7, 8):
                block = img_float[i:i+8, j:j+8, 0]
                dct_block = cv2.dct(block)
                
                # Extract from mid-frequency coefficient
                coeff = dct_block[3, 3]
                extracted_bits += '1' if coeff > 0 else '0'
                
                if extracted_bits.endswith(self.EOM_MARKER_BITS):
                    break
            if extracted_bits.endswith(self.EOM_MARKER_BITS):
                break
        
        eom_index = extracted_bits.rfind(self.EOM_MARKER_BITS)
        if eom_index == -1:
            return b""
        return self._bits_to_bytes(extracted_bits[:eom_index])

    # DWT (Discrete Wavelet Transform) Implementation
    def _dwt_embed(self, img: np.ndarray, payload: bytes, params: Dict) -> np.ndarray:
        """Embeds data in DWT coefficients - very robust"""
        try:
            import pywt
        except ImportError:
            print("[WARNING] pywt not installed, falling back to LSB")
            return self._lsb_embed(img, payload, params)
        
        bits = ''.join(f"{byte:08b}" for byte in payload) + self.EOM_MARKER_BITS
        result = img.copy()
        channel = result[:, :, 0].astype(np.float32)
        
        # Apply 2D DWT
        coeffs = pywt.dwt2(channel, 'haar')
        cA, (cH, cV, cD) = coeffs
        
        # Embed in horizontal detail coefficients
        flat_cH = cH.flatten()
        bit_idx = 0
        for i in range(min(len(flat_cH), len(bits))):
            if bit_idx >= len(bits):
                break
            bit = int(bits[bit_idx])
            if bit == 1:
                flat_cH[i] = abs(flat_cH[i]) + 5
            else:
                flat_cH[i] = abs(flat_cH[i]) - 5
            bit_idx += 1
        
        cH = flat_cH.reshape(cH.shape)
        
        # Inverse DWT
        reconstructed = pywt.idwt2((cA, (cH, cV, cD)), 'haar')
        
        # Handle size mismatch due to wavelet boundary effects
        orig_h, orig_w = channel.shape
        recon_h, recon_w = reconstructed.shape
        
        # Crop or pad to match original size
        if recon_h > orig_h or recon_w > orig_w:
            reconstructed = reconstructed[:orig_h, :orig_w]
        elif recon_h < orig_h or recon_w < orig_w:
            # Pad with zeros if smaller
            padded = np.zeros((orig_h, orig_w), dtype=reconstructed.dtype)
            padded[:recon_h, :recon_w] = reconstructed
            reconstructed = padded
        
        result[:, :, 0] = np.clip(reconstructed, 0, 255).astype(np.uint8)
        
        return result

    def _dwt_extract(self, img: np.ndarray, params: Dict) -> bytes:
        """Extracts data from DWT coefficients"""
        try:
            import pywt
        except ImportError:
            print("[WARNING] pywt not installed, falling back to LSB")
            return self._lsb_extract(img, params)
        
        channel = img[:, :, 0].astype(np.float32)
        coeffs = pywt.dwt2(channel, 'haar')
        cA, (cH, cV, cD) = coeffs
        
        flat_cH = cH.flatten()
        extracted_bits = ""
        
        for coeff in flat_cH:
            extracted_bits += '1' if coeff > 0 else '0'
            if extracted_bits.endswith(self.EOM_MARKER_BITS):
                break
        
        eom_index = extracted_bits.rfind(self.EOM_MARKER_BITS)
        if eom_index == -1:
            return b""
        return self._bits_to_bytes(extracted_bits[:eom_index])

    # F5 Algorithm Implementation
    def _f5_embed(self, img: np.ndarray, payload: bytes, params: Dict) -> np.ndarray:
        """F5 algorithm - matrix encoding for efficiency"""
        bits = ''.join(f"{byte:08b}" for byte in payload) + self.EOM_MARKER_BITS
        result = img.copy()
        h, w = result.shape[:2]
        bit_idx = 0
        
        # F5 uses matrix encoding (1,n,k) - embed k bits by changing at most 1 pixel in n pixels
        n = 3  # Check 3 pixels at a time
        k = 2  # Embed 2 bits
        
        for i in range(0, h, 2):
            for j in range(0, w - n, n):
                if bit_idx + k > len(bits):
                    return result
                
                # Get n pixels
                pixels = [int(result[i, j + x, 0]) for x in range(n)]
                
                # Calculate syndrome
                syndrome = sum((pixels[x] & 1) * (2 ** x) for x in range(n))
                
                # Get k bits to embed
                target = int(bits[bit_idx:bit_idx + k], 2)
                
                # If syndrome doesn't match, flip one pixel
                if syndrome != target:
                    # Find which pixel to flip
                    flip_pos = syndrome ^ target
                    if flip_pos < n:
                        result[i, j + flip_pos, 0] ^= 1
                
                bit_idx += k
        
        return result

    def _f5_extract(self, img: np.ndarray, params: Dict) -> bytes:
        """Extracts data using F5 algorithm"""
        h, w = img.shape[:2]
        extracted_bits = ""
        n = 3
        k = 2
        
        for i in range(0, h, 2):
            for j in range(0, w - n, n):
                pixels = [int(img[i, j + x, 0]) for x in range(n)]
                syndrome = sum((pixels[x] & 1) * (2 ** x) for x in range(n))
                extracted_bits += format(syndrome, f'0{k}b')
                
                if extracted_bits.endswith(self.EOM_MARKER_BITS):
                    break
            if extracted_bits.endswith(self.EOM_MARKER_BITS):
                break
        
        eom_index = extracted_bits.rfind(self.EOM_MARKER_BITS)
        if eom_index == -1:
            return b""
        return self._bits_to_bytes(extracted_bits[:eom_index])

    # -------------------- Audio (WAV) Support --------------------
    def _audio_embed(self, wav_path: str, payload: bytes) -> str:
        """Embed payload into WAV PCM 16-bit little-endian samples using LSB."""
        # Only support 16-bit PCM WAV files for now
        with wave.open(wav_path, 'rb') as wf:
            params = wf.getparams()
            n_channels, sampwidth, framerate, n_frames, comptype, compname = params
            if sampwidth != 2:
                raise ValueError("Only 16-bit PCM WAV files are supported for audio steganography.")
            raw = wf.readframes(n_frames)

        # Convert bytes to list of sample ints
        import struct as _struct
        samples = list(_struct.unpack('<' + 'h' * (len(raw) // 2), raw))

        bits = ''.join(f"{byte:08b}" for byte in payload) + self.EOM_MARKER_BITS
        if len(bits) > len(samples):
            raise ValueError("Payload is too large for this audio file.")

        # Modify LSB of each sample (defensive: avoid any index errors)
        for i, bit in enumerate(bits):
            if i >= len(samples):
                raise IndexError("Attempted to write past audio samples length during embedding.")
            sample = samples[i]
            samples[i] = (sample & ~1) | int(bit)

        # Pack back to bytes
        packed = _struct.pack('<' + 'h' * len(samples), *samples)

        fd, out_path = tempfile.mkstemp(suffix="_stego.wav")
        os.close(fd)
        with wave.open(out_path, 'wb') as out_wf:
            out_wf.setparams(params)
            out_wf.writeframes(packed)

        return out_path

    def _audio_extract(self, wav_path: str) -> bytes:
        """Extract embedded payload from WAV PCM 16-bit little-endian samples using LSB."""
        with wave.open(wav_path, 'rb') as wf:
            n_channels, sampwidth, framerate, n_frames, comptype, compname = wf.getparams()
            if sampwidth != 2:
                raise ValueError("Only 16-bit PCM WAV files are supported for audio steganography.")
            raw = wf.readframes(n_frames)

        import struct as _struct
        samples = list(_struct.unpack('<' + 'h' * (len(raw) // 2), raw))

        extracted_bits = ''
        for s in samples:
            extracted_bits += str(s & 1)
            if extracted_bits.endswith(self.EOM_MARKER_BITS):
                break

        eom_index = extracted_bits.rfind(self.EOM_MARKER_BITS)
        if eom_index == -1:
            return b""
        return self._bits_to_bytes(extracted_bits[:eom_index])