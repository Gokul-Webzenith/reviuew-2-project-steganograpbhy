// @ts-nocheck
import React, { useEffect, useMemo, useRef, useState, DragEvent } from 'react';
import axios from 'axios';

interface ExtractedData {
  type: string;
  content?: string;
  filename?: string;
  stego_method?: string;
  timestamp?: number;
}

const SUPPORTED_ENCRYPTION_ALGOS = ['AES-256', 'RSA-2048', 'Blowfish', 'Salsa20', 'ChaCha20'] as const;
const MAX_LEVEL = 5;

const ensureLength = (arr: string[], length: number, fill: string) => {
  const next = [...arr];
  while (next.length < length) next.push(fill);
  if (next.length > length) next.length = length;
  return next;
};

const ExtractPage: React.FC = () => {
  const [stegoFile, setStegoFile] = useState<File | null>(null);
  const [mode, setMode] = useState<'AUTO' | 'MANUAL'>('AUTO');
  const [encryptionLevel, setEncryptionLevel] = useState(1);
  const [encryptionAlgorithms, setEncryptionAlgorithms] = useState<string[]>(['AES-256']);
  const [detectedChain, setDetectedChain] = useState<string[] | null>(null);
  const [isDetecting, setIsDetecting] = useState(false);

  const [password, setPassword] = useState('');
  const [privateKey, setPrivateKey] = useState('');
  const [timestamp, setTimestamp] = useState('');

  const [isLoading, setIsLoading] = useState(false);
  const [result, setResult] = useState<string | null>(null);
  const [error, setError] = useState<string | null>(null);
  const [extractedData, setExtractedData] = useState<ExtractedData | null>(null);
  const [extractedPreviewUrl, setExtractedPreviewUrl] = useState<string | null>(null);
  const fileInputRef = useRef<HTMLInputElement>(null);

  const manualChain = useMemo(
    () => ensureLength(encryptionAlgorithms, encryptionLevel, 'AES-256'),
    [encryptionAlgorithms, encryptionLevel]
  );

  const activeChain = useMemo(() => {
    if (mode === 'AUTO') return detectedChain || [];
    return manualChain;
  }, [detectedChain, manualChain, mode]);

  const needsPassword = useMemo(
    () => activeChain.some((m) => ['AES-256', 'Blowfish', 'Salsa20', 'ChaCha20'].includes(m)),
    [activeChain]
  );

  const needsPrivateKey = useMemo(
    () => activeChain.includes('RSA-2048'),
    [activeChain]
  );

  const handleFileDrop = (e: DragEvent<HTMLDivElement>) => {
    e.preventDefault();
    const files = e.dataTransfer.files;
    if (files.length > 0) setStegoFile(files[0]);
  };

  const handleFileSelect = (e: React.ChangeEvent<HTMLInputElement>) => {
    const files = e.target.files;
    if (files && files.length > 0) setStegoFile(files[0]);
  };

  const isVideoFile = (file: File) => {
    const name = file.name.toLowerCase();
    const mime = (file as any).type || '';
    if (typeof mime === 'string' && mime.startsWith('video/')) return true;
    const videoExt = ['.mp4', '.avi', '.mov', '.mkv', '.wmv', '.flv', '.webm', '.3gp', '.mpeg', '.mpg', '.m4v'];
    return videoExt.some((ext) => name.endsWith(ext));
  };

  useEffect(() => {
    const run = async () => {
      if (!stegoFile) {
        setDetectedChain(null);
        return;
      }
      if (mode !== 'AUTO') return;

      setIsDetecting(true);
      setError(null);
      setDetectedChain(null);

      try {
        const formData = new FormData();
        formData.append('stego_file', stegoFile);
        if (isVideoFile(stegoFile)) {
          formData.append('timestamp', timestamp ? timestamp : '0');
        }
        const resp = await axios.post('/api/extract/header', formData, {
          headers: { 'Content-Type': 'multipart/form-data' },
        });

        const header = resp.data || {};
        const cryptoMeta = header.crypto_meta || {};

        let chain: any = cryptoMeta.encryption_chain;
        // New format: list of { method, params }
        if (Array.isArray(chain) && chain.length && typeof chain[0] === 'object' && chain[0] !== null) {
          chain = chain
            .map((item: any) => item?.method)
            .filter((m: any) => typeof m === 'string' && m.length);
        }

        // Legacy: header crypto_method only
        if (!Array.isArray(chain) || chain.length === 0) {
          chain = header.crypto_method ? [header.crypto_method] : [];
        }

        if (!Array.isArray(chain) || chain.length === 0) {
          setError('Auto-detect failed: no encryption chain found in embedded header.');
          setDetectedChain([]);
          return;
        }

        setDetectedChain(chain);
      } catch (err: any) {
        setError(err?.message || 'Auto-detect failed while reading header.');
        setDetectedChain([]);
      } finally {
        setIsDetecting(false);
      }
    };

    run();
  }, [mode, stegoFile, timestamp]);

  const handleSubmit = async (e: React.FormEvent) => {
    e.preventDefault();
    if (!stegoFile) {
      setError('Please select a stego file');
      return;
    }

    if (mode === 'AUTO') {
      if (isDetecting) {
        setError('Please wait for auto-detection to finish.');
        return;
      }
      if (!activeChain.length) {
        setError('Auto-detect did not find an encryption chain. Please switch to Manual mode.');
        return;
      }
    }

    if (needsPassword && !password.trim()) {
      setError('Password is required to decrypt for the selected/embedded encryption chain.');
      return;
    }

    if (needsPrivateKey && !privateKey.trim()) {
      setError('RSA private key is required because the encryption chain includes RSA-2048.');
      return;
    }

    setIsLoading(true);
    setError(null);
    setResult(null);
    setExtractedData(null);
    setExtractedPreviewUrl(null);

    try {
      const formData = new FormData();
      formData.append('stego_file', stegoFile);
      formData.append('encryption_method', mode === 'AUTO' ? 'AUTO' : manualChain.join(','));

      const keyParams: any = { encryption_chain: activeChain };
      if (needsPrivateKey) keyParams.private_key = privateKey.trim();
      if (needsPassword) keyParams.password = password.trim();
      formData.append('key_params', JSON.stringify(keyParams));

      if (isVideoFile(stegoFile)) {
        formData.append('timestamp', timestamp ? timestamp : '0');
      }

      const response = await axios.post('/api/extract', formData, {
        responseType: 'blob',
        headers: { 'Content-Type': 'multipart/form-data' },
      });

      const blob = response.data;
      let textData: string | null = null;

      try {
        textData = await blob.text();
      } catch {
        textData = null;
      }

      if (textData) {
        try {
          const jsonData = JSON.parse(textData);
          if (jsonData.type === 'text') {
            setExtractedData(jsonData);
            setResult('Secret text successfully extracted!');
            return;
          }
        } catch {
          // not json
        }
      }

      let filename = 'extracted_secret';
      const disposition = response.headers['content-disposition'];
      if (disposition) {
        const match = disposition.match(/filename="?([^";]+)"?/);
        if (match && match[1]) filename = match[1];
      }

      const url = window.URL.createObjectURL(blob);
      const link = document.createElement('a');
      link.href = url;
      link.setAttribute('download', filename);
      document.body.appendChild(link);
      link.click();
      link.remove();

      setResult(`Secret file successfully extracted as ${filename}!`);

      if (blob.type.startsWith('image/') || blob.type.startsWith('video/') || blob.type.startsWith('audio/')) {
        setExtractedPreviewUrl(url);
        const mediaType = blob.type.startsWith('image/') ? 'image' : blob.type.startsWith('video/') ? 'video' : 'audio';
        setExtractedData({ type: mediaType, filename });
      } else {
        window.URL.revokeObjectURL(url);
      }
    } catch (err: any) {
      if (err.response?.data) {
        const reader = new FileReader();
        reader.onload = () => {
          try {
            const errorData = JSON.parse(reader.result as string);
            setError(errorData.detail || 'An error occurred during extraction.');
          } catch {
            setError('An unknown error occurred during extraction.');
          }
        };
        reader.readAsText(err.response.data);
      } else {
        setError(err.message || 'An error occurred while extracting the secret');
      }
    } finally {
      setIsLoading(false);
    }
  };

  return (
    <div className="card">
      <h2>🔍 Extract Secret</h2>
      <form onSubmit={handleSubmit}>
        <div className="form-group">
          <label>Stego Media (Image/Video/Audio)</label>
          <div
            className="file-upload"
            onDrop={handleFileDrop}
            onDragOver={(e) => e.preventDefault()}
            onClick={() => fileInputRef.current?.click()}
          >
            {stegoFile ? stegoFile.name : 'Click to select or drag & drop'}
            <input
              ref={fileInputRef}
              type="file"
              accept="image/*,video/*,audio/*"
              onChange={handleFileSelect}
              style={{ display: 'none' }}
            />
          </div>
        </div>

        <div className="form-group">
          <label>Encryption Mode</label>
          <select
            className="form-control"
            value={mode}
            onChange={(e) => setMode(e.target.value as any)}
          >
            <option value="AUTO">AUTO (Detect from stego)</option>
            <option value="MANUAL">MANUAL</option>
          </select>
          {mode === 'AUTO' && stegoFile && (
            <small className="small-muted">
              {isDetecting
                ? 'Detecting encryption chain from header...'
                : detectedChain?.length
                  ? `Detected chain: ${detectedChain.join(' → ')}`
                  : 'Upload a stego file to detect the encryption chain.'}
            </small>
          )}
        </div>

        {mode === 'MANUAL' && (
          <>
            <div className="form-group">
              <label>Encryption Level</label>
              <select
                className="form-control"
                value={encryptionLevel}
                onChange={(e) => {
                  const lvl = Math.max(1, Math.min(MAX_LEVEL, parseInt(e.target.value, 10) || 1));
                  setEncryptionLevel(lvl);
                  setEncryptionAlgorithms((prev) => ensureLength(prev, lvl, prev[0] || 'AES-256'));
                }}
              >
                {[1, 2, 3, 4, 5].map((lvl) => (
                  <option key={lvl} value={lvl}>
                    Level {lvl}
                  </option>
                ))}
              </select>
            </div>

            {Array.from({ length: encryptionLevel }).map((_, idx) => (
              <div className="form-group" key={idx}>
                <label>Encryption Algorithm {idx + 1}</label>
                <select
                  className="form-control"
                  value={manualChain[idx] || 'AES-256'}
                  onChange={(e) => {
                    const updated = ensureLength(encryptionAlgorithms, encryptionLevel, 'AES-256');
                    updated[idx] = e.target.value;
                    setEncryptionAlgorithms(updated);
                  }}
                >
                  {SUPPORTED_ENCRYPTION_ALGOS.map((algo) => (
                    <option key={algo} value={algo}>
                      {algo}
                    </option>
                  ))}
                </select>
              </div>
            ))}
          </>
        )}

        {(needsPrivateKey || needsPassword) && (
          <div className="form-group">
            <label>Decryption Credentials</label>
            {needsPrivateKey && (
              <textarea
                className="form-control"
                value={privateKey}
                onChange={(e) => setPrivateKey(e.target.value)}
                placeholder="Paste your RSA private key here"
                rows={6}
              />
            )}
            {needsPassword && (
              <input
                className="form-control"
                type="password"
                value={password}
                onChange={(e) => setPassword(e.target.value)}
                placeholder="Enter password used during embedding"
              />
            )}
          </div>
        )}

        {stegoFile && isVideoFile(stegoFile) && (
          <div className="form-group">
            <label>Timestamp (seconds)</label>
            <input
              type="number"
              className="form-control"
              value={timestamp}
              onChange={(e) => setTimestamp(e.target.value)}
              step="0.1"
              min="0"
              placeholder="0.0"
            />
          </div>
        )}

        <button type="submit" className="btn btn-block" disabled={isLoading}>
          {isLoading ? 'Extracting...' : '🔍 Extract Secret'}
        </button>
      </form>

      {isLoading && (
        <div className="loading">
          <div className="loading-spinner"></div>
          <p>Processing your request...</p>
        </div>
      )}

      {error && (
        <div className="error-message">
          <strong>Error:</strong> {error}
        </div>
      )}

      {result && (
        <div className="result-section">
          <h3>Result</h3>
          <p>{result}</p>
        </div>
      )}

      {extractedData?.type === 'text' && (
        <div className="result-section">
          <h4>Extracted Text:</h4>
          <pre>{extractedData.content}</pre>
        </div>
      )}

      {extractedPreviewUrl && extractedData && (
        <div className="result-section">
          {extractedData.type === 'video' ? (
            <video src={extractedPreviewUrl} controls style={{ maxWidth: '100%' }} />
          ) : extractedData.type === 'audio' ? (
            <audio src={extractedPreviewUrl} controls />
          ) : (
            <img
              src={extractedPreviewUrl}
              alt="Extracted Preview"
              style={{ maxWidth: '100%', borderRadius: '8px' }}
            />
          )}
        </div>
      )}
    </div>
  );
};

export default ExtractPage;