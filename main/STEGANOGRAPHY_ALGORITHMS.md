# Steganography Algorithms Implementation

## Overview
This system implements 5 different steganography algorithms, each with unique characteristics and use cases.

---

## 1. LSB (Least Significant Bit)

### Description
Replaces the least significant bit of each pixel with secret data bits.

### How It Works
- Converts secret data to binary
- Replaces the LSB of each pixel value
- Minimal visual impact (changes pixel values by ±1)

### Use Cases
- ✅ Simple images with low compression
- ✅ PNG, BMP formats
- ✅ Quick embedding/extraction
- ❌ Not robust to compression
- ❌ Vulnerable to statistical attacks

### Capacity
**High** - 1 bit per pixel channel (3 bits per RGB pixel)

### Best For
- Images that won't be re-compressed
- Fast processing requirements
- Maximum capacity needs

---

## 2. PVD (Pixel Value Differencing)

### Description
Embeds data based on the difference between adjacent pixel values.

### How It Works
- Processes pixels in pairs
- Calculates difference between adjacent pixels
- Embeds 3-5 bits per pair based on difference magnitude
- Adjusts pixel values to encode data

### Use Cases
- ✅ Complex images with varied textures
- ✅ Higher capacity than LSB
- ✅ Better resistance to statistical analysis
- ❌ Moderate computational cost

### Capacity
**Very High** - 3-5 bits per pixel pair (adaptive)

### Best For
- Natural images with high complexity
- When you need more capacity than LSB
- Images with varied pixel values

---

## 3. DCT (Discrete Cosine Transform)

### Description
Embeds data in the frequency domain using DCT coefficients.

### How It Works
- Divides image into 8x8 blocks
- Applies DCT to each block
- Modifies mid-frequency coefficients
- Applies inverse DCT

### Use Cases
- ✅ **Excellent for videos**
- ✅ Robust to JPEG compression
- ✅ Resistant to filtering
- ✅ Works well with lossy codecs
- ❌ Lower capacity than spatial methods

### Capacity
**Medium** - 1 bit per 8x8 block

### Best For
- **Video steganography** (recommended)
- JPEG images
- Media that will be compressed
- When robustness is more important than capacity

---

## 4. F5 Algorithm

### Description
Advanced JPEG steganography using matrix encoding.

### How It Works
- Uses (1,n,k) matrix encoding
- Embeds k bits by changing at most 1 pixel in n pixels
- Calculates syndrome for pixel groups
- Highly efficient embedding

### Use Cases
- ✅ JPEG images
- ✅ Efficient embedding (fewer changes)
- ✅ Resistant to statistical attacks
- ✅ Good security
- ❌ Complex implementation

### Capacity
**Medium-High** - 2 bits per 3 pixels (matrix encoded)

### Best For
- JPEG format specifically
- When you need efficiency
- Security-critical applications
- Minimizing visual artifacts

---

## 5. DWT (Discrete Wavelet Transform)

### Description
Embeds data in wavelet coefficients for maximum robustness.

### How It Works
- Applies 2D Haar wavelet transform
- Embeds in horizontal detail coefficients (cH)
- Modifies coefficients based on bit values
- Applies inverse wavelet transform

### Use Cases
- ✅ **Best for videos**
- ✅ Very robust to compression
- ✅ Resistant to noise and filtering
- ✅ Works with lossy formats
- ❌ Requires PyWavelets library

### Capacity
**Medium** - 1 bit per wavelet coefficient

### Best For
- **Video steganography** (highly recommended)
- Compressed media
- When maximum robustness is needed
- Medical/scientific images

---

## Algorithm Comparison

| Algorithm | Capacity | Robustness | Speed | Best Format | Video Support |
|-----------|----------|------------|-------|-------------|---------------|
| **LSB**   | ⭐⭐⭐⭐⭐ | ⭐         | ⭐⭐⭐⭐⭐ | PNG, BMP    | ✅ (lossless only) |
| **PVD**   | ⭐⭐⭐⭐⭐ | ⭐⭐        | ⭐⭐⭐⭐   | PNG, complex| ✅ (lossless only) |
| **DCT**   | ⭐⭐⭐    | ⭐⭐⭐⭐     | ⭐⭐⭐     | JPEG, Video | ✅✅ **Recommended** |
| **F5**    | ⭐⭐⭐⭐   | ⭐⭐⭐⭐     | ⭐⭐⭐     | JPEG        | ✅ (moderate) |
| **DWT**   | ⭐⭐⭐    | ⭐⭐⭐⭐⭐   | ⭐⭐       | All, Video  | ✅✅✅ **Best** |

---

## Recommendations

### For Images:
- **PNG/BMP**: Use **LSB** or **PVD** for maximum capacity
- **JPEG**: Use **F5** or **DCT** for compression resistance
- **Security-critical**: Use **F5** or **DWT**

### For Videos:
1. **DWT** (Best) - Maximum robustness, works with any codec
2. **DCT** (Excellent) - Good balance of capacity and robustness
3. **LSB/PVD** (Only with lossless codecs like FFV1/HFYU)

### General Guidelines:
- **Need capacity?** → LSB or PVD
- **Need robustness?** → DWT or DCT
- **Need efficiency?** → F5
- **Working with video?** → DWT or DCT
- **Quick & simple?** → LSB

---

## Technical Notes

### Video Embedding Process:
1. Extract frame at specified timestamp
2. Apply chosen steganography algorithm to frame
3. Replace original frame with stego frame
4. Write video with lossless codec (FFV1/HFYU)

### Extraction Process:
1. Open video and seek to timestamp
2. Extract frame
3. Apply corresponding extraction algorithm
4. Decrypt and return secret data

### Dependencies:
- **OpenCV**: DCT operations, video I/O
- **NumPy**: Array operations
- **PyWavelets**: DWT operations (optional, falls back to LSB if not installed)

---

## Installation

```bash
# Install all dependencies
pip install -r requirements.txt

# For DWT support (optional)
pip install PyWavelets
```

---

## Usage Example

```python
# Backend automatically selects the algorithm based on user choice
# All algorithms work for both images and videos

# For videos, use DCT or DWT for best results
# For images, any algorithm works depending on your needs
```
