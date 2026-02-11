// @ts-nocheck
import React, { useEffect, useMemo, useRef, useState } from 'react';
import axios from 'axios';

interface Algorithms {
  encryption: string[];
  steganography: string[];
}

const SUPPORTED_ENCRYPTION_ALGOS = ['AES-256', 'RSA-2048', 'Blowfish', 'Salsa20', 'ChaCha20'] as const;
const MAX_LEVEL = 5;

const ensureLength = (arr: string[], length: number, fill: string) => {
  const next = [...arr];
  while (next.length < length) next.push(fill);
  if (next.length > length) next.length = length;
  return next;
};

const EmbedPage: React.FC = () => {
  const [coverFile, setCoverFile] = useState<File | null>(null);
  const [secretText, setSecretText] = useState('');
  const [secretFile, setSecretFile] = useState<File | null>(null);

  const [encryptionLevel, setEncryptionLevel] = useState(1);
  const [encryptionAlgorithms, setEncryptionAlgorithms] = useState<string[]>(['AES-256']);

  const [stegoMethod, setStegoMethod] = useState('LSB');
  const [password, setPassword] = useState('');
  const [publicKey, setPublicKey] = useState('');
  const [timestamp, setTimestamp] = useState('');

  const [generatedPrivateKey, setGeneratedPrivateKey] = useState<string | null>(null);
  const [isKeyCopied, setIsKeyCopied] = useState(false);
  const [isLoading, setIsLoading] = useState(false);
  const [result, setResult] = useState<string | null>(null);
  const [error, setError] = useState<string | null>(null);

  const [algorithms, setAlgorithms] = useState<Algorithms | null>(null);
  const [stegoUrl, setStegoUrl] = useState<string | null>(null);
  const [stegoFilename, setStegoFilename] = useState<string | null>(null);
  const [pemUrl, setPemUrl] = useState<string | null>(null);
  const [pemFilename, setPemFilename] = useState<string | null>(null);

  const coverFileInputRef = useRef<HTMLInputElement>(null);
  const secretFileInputRef = useRef<HTMLInputElement>(null);

  const normalizedChain = useMemo(
    () => ensureLength(encryptionAlgorithms, encryptionLevel, encryptionAlgorithms[0] || 'AES-256'),
    [encryptionAlgorithms, encryptionLevel]
  );

  const needsPassword = normalizedChain.some((m) => ['AES-256', 'Blowfish', 'Salsa20', 'ChaCha20'].includes(m)) || stegoMethod === 'F5';
  const needsPublicKey = normalizedChain.includes('RSA-2048');

  useEffect(() => {
    const fetchAlgorithms = async () => {
      try {
        const response = await axios.get('/api/algorithms');
        const data: Algorithms = response.data;
        const defaultEncryption = [...SUPPORTED_ENCRYPTION_ALGOS];
        const defaultStego = ['LSB', 'PVD', 'DCT', 'F5', 'DWT'];
        const mergedStego = Array.from(new Set([...(data?.steganography || []), ...defaultStego]));
        setAlgorithms({ encryption: defaultEncryption, steganography: mergedStego });
        setStegoMethod(mergedStego[0] || 'LSB');
      } catch {
        setAlgorithms({
          encryption: [...SUPPORTED_ENCRYPTION_ALGOS],
          steganography: ['LSB', 'PVD', 'DCT', 'F5', 'DWT'],
        });
        setStegoMethod('LSB');
      }
    };
    fetchAlgorithms();
  }, []);

  const isVideoFile = (file: File | null) => {
    if (!file) return false;
    const name = file.name.toLowerCase();
    const mime = (file as any).type || '';
    if (typeof mime === 'string' && mime.startsWith('video/')) return true;
    const videoExt = ['.mp4', '.avi', '.mov', '.mkv', '.wmv', '.flv', '.webm', '.3gp', '.mpeg', '.mpg', '.m4v'];
    return videoExt.some((ext) => name.endsWith(ext));
  };

  const isAudioFile = (file: File | null) => {
    if (!file) return false;
    const name = file.name.toLowerCase();
    const mime = (file as any).type || '';
    if (typeof mime === 'string' && mime.startsWith('audio/')) return true;
    const audioExt = ['.wav', '.mp3', '.flac', '.aiff', '.aif', '.ogg', '.m4a'];
    return audioExt.some((ext) => name.endsWith(ext));
  };

  const getAvailableStegoMethods = () => {
    if (!algorithms) return [];
    return algorithms.steganography;
  };

  const handleCopyKey = () => {
    if (!generatedPrivateKey) return;
    navigator.clipboard.writeText(generatedPrivateKey);
    setIsKeyCopied(true);
    setTimeout(() => setIsKeyCopied(false), 2000);
  };

  const handleDownloadKey = () => {
    if (!generatedPrivateKey) return;
    const blob = new Blob([generatedPrivateKey], { type: 'application/x-pem-file' });
    const url = window.URL.createObjectURL(blob);
    const a = document.createElement('a');
    a.href = url;
    a.setAttribute('download', pemFilename || 'private_key.pem');
    document.body.appendChild(a);
    a.click();
    a.remove();
    window.URL.revokeObjectURL(url);
  };

  const handleSubmit = async (e: React.FormEvent) => {
    e.preventDefault();
    if (!coverFile) {
      setError('Please select a cover file.');
      return;
    }
    if (!secretText && !secretFile) {
      setError('Please provide either secret text or a secret file.');
      return;
    }

    if (needsPassword && !password.trim()) {
      setError('Password is required for the selected encryption/steganography settings.');
      return;
    }

    if (needsPublicKey && !publicKey.trim()) {
      setError('RSA public key is required because the encryption chain includes RSA-2048.');
      return;
    }

    setIsLoading(true);
    setError(null);
    setResult(null);
    setGeneratedPrivateKey(null);
    setPemUrl(null);
    setPemFilename(null);
    setStegoUrl(null);
    setStegoFilename(null);

    try {
      const formData = new FormData();
      formData.append('cover_file', coverFile);
      formData.append('encryption_method', normalizedChain.join(','));
      formData.append('stego_method', stegoMethod);

      if (secretText) formData.append('secret_text', secretText);
      else if (secretFile) formData.append('secret_file', secretFile);

      const coverIsVideo = isVideoFile(coverFile);
      const coverIsAudio = isAudioFile(coverFile);
      formData.append('cover_is_video', String(coverIsVideo));
      formData.append('cover_is_audio', String(coverIsAudio));
      formData.append('cover_mime', (coverFile as any).type || '');

      if (coverIsVideo) {
        formData.append('timestamp', timestamp ? timestamp : '0');
      } else if (timestamp) {
        formData.append('timestamp', timestamp);
      }

      const keyParams: any = { encryption_chain: normalizedChain };
      if (needsPassword) keyParams.password = password.trim();
      if (needsPublicKey) keyParams.public_key = publicKey.trim();
      formData.append('key_params', JSON.stringify(keyParams));

      const endpoint = coverIsVideo ? '/api/embed/video' : coverIsAudio ? '/api/embed/audio' : '/api/embed';
      const response = await axios.post(endpoint, formData, { responseType: 'blob' });

      const friendlyFileName = coverFile.name.substring(0, coverFile.name.lastIndexOf('.')) || coverFile.name;

      try {
        const genKeyHeader = response.headers['x-generated-private-key'];
        if (genKeyHeader && typeof genKeyHeader === 'string') {
          const decodedKey = atob(genKeyHeader);
          setGeneratedPrivateKey(decodedKey);
          setPemFilename(`private_key_${friendlyFileName}.pem`);
        }
      } catch {
        // ignore
      }

      try {
        const genKeyUrl = response.headers['x-generated-private-key-url'];
        if (genKeyUrl && typeof genKeyUrl === 'string') {
          const relativePath = genKeyUrl.startsWith('/') ? genKeyUrl : `${window.location.origin}${genKeyUrl}`;
          const resp = await axios.get(relativePath, { responseType: 'text' });
          if (resp.status === 200) {
            setGeneratedPrivateKey(resp.data as string);
            setPemFilename(`private_key_${friendlyFileName}.pem`);
            setPemUrl(relativePath);
          }
        }
      } catch {
        // ignore
      }

      const blob = new Blob([response.data]);
      const url = window.URL.createObjectURL(blob);

      let downloadName = '';
      const disposition = response.headers['content-disposition'] || response.headers['Content-Disposition'];
      if (disposition) {
        const match = disposition.match(/filename="?([^";]+)"?/i);
        if (match && match[1]) downloadName = match[1];
      }
      if (!downloadName) {
        downloadName = `stego_${friendlyFileName}${coverIsVideo ? '.avi' : coverIsAudio ? '.wav' : '.png'}`;
      }

      setStegoUrl(url);
      setStegoFilename(downloadName);

      try {
        const a = document.createElement('a');
        a.href = url;
        a.setAttribute('download', downloadName);
        document.body.appendChild(a);
        a.click();
        a.remove();
      } catch {
        // ignore
      }

      setResult('Secret successfully embedded!');
    } catch (err: any) {
      if (err.response?.data) {
        const reader = new FileReader();
        reader.onload = () => {
          try {
            const errorData = JSON.parse(reader.result as string);
            setError(errorData.detail || (reader.result as string) || 'An unknown error occurred during embedding.');
          } catch {
            // If response is not JSON, show raw text to aid debugging
            setError((reader.result as string) || 'An unknown error occurred during embedding.');
          }
        };
        reader.readAsText(err.response.data);
      } else {
        setError(err.message || 'A network error occurred. Could not connect to the backend.');
      }
    } finally {
      setIsLoading(false);
    }
  };

  return (
    <div className="card">
      <h2>🔐 Embed Secret</h2>
      <form onSubmit={handleSubmit}>
        <div className="form-group">
          <label htmlFor="cover-file-input">Cover Media (Image/Video/Audio)</label>
          <div className="file-upload" onClick={() => coverFileInputRef.current?.click()}>
            <div className="file-upload-text">{coverFile ? coverFile.name : 'Click to select or drag & drop'}</div>
            <input
              id="cover-file-input"
              ref={coverFileInputRef}
              className="hidden-file-input"
              type="file"
              accept="image/*,video/*,audio/*"
              onChange={(e) => setCoverFile(e.target.files?.[0] || null)}
            />
          </div>
        </div>

        <div className="form-group">
          <label>Secret Text</label>
          <textarea
            className="form-control"
            value={secretText}
            onChange={(e) => {
              setSecretText(e.target.value);
              setSecretFile(null);
            }}
            placeholder="Enter your secret message here..."
            rows={4}
            disabled={!!secretFile}
          />
          <div className="or-divider">OR</div>
          <div className="file-upload" onClick={() => secretFileInputRef.current?.click()}>
            <div className="file-upload-text">{secretFile ? secretFile.name : 'Click to select a secret file'}</div>
            <input
              ref={secretFileInputRef}
              className="hidden-file-input"
              type="file"
              onChange={(e) => {
                setSecretFile(e.target.files?.[0] || null);
                setSecretText('');
              }}
            />
          </div>
        </div>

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
              value={normalizedChain[idx] || 'AES-256'}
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

        <div className="form-group">
          <label>Steganography Method</label>
          <select
            className="form-control"
            value={stegoMethod}
            onChange={(e) => setStegoMethod(e.target.value)}
            disabled={!algorithms}
          >
            {(getAvailableStegoMethods().length ? getAvailableStegoMethods() : ['LSB']).map((m) => (
              <option key={m} value={m}>
                {m}
              </option>
            ))}
          </select>
        </div>

        {(needsPassword || needsPublicKey) && (
          <div className="form-group">
            <label>Encryption Key</label>
            {needsPassword && (
              <input
                className="form-control"
                type="password"
                value={password}
                onChange={(e) => setPassword(e.target.value)}
                placeholder="Password"
              />
            )}
            {needsPublicKey && (
              <textarea
                className="form-control"
                value={publicKey}
                onChange={(e) => setPublicKey(e.target.value)}
                placeholder="Paste RSA public key (PEM)"
                rows={5}
              />
            )}
          </div>
        )}

        {isVideoFile(coverFile) && (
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
          {isLoading ? 'Embedding...' : '🔐 Embed Secret'}
        </button>
      </form>

      {isLoading && (
        <div className="loading">
          <div className="loading-spinner"></div>
          <p>Embedding secret...</p>
        </div>
      )}

      {error && (
        <div className="error-message">
          <strong>Error:</strong> {error}
        </div>
      )}

      {result && (
        <div className="result-section">
          <h3>✅ Success!</h3>
          <p>{result}</p>
        </div>
      )}

      {stegoUrl && stegoFilename && (
        <div className="result-section">
          <h4>Download stego file</h4>
          <a className="btn" href={stegoUrl} download={stegoFilename}>
            Download {stegoFilename}
          </a>
        </div>
      )}

      {generatedPrivateKey && (
        <div className="result-section tech-details">
          <h4>Generated RSA Private Key:</h4>
          <p>
            <strong>IMPORTANT:</strong> Save this key! You will need it to extract your secret.
          </p>
          <pre>{generatedPrivateKey}</pre>
          <button onClick={handleCopyKey} className="btn btn-small">
            {isKeyCopied ? 'Copied!' : 'Copy Key'}
          </button>
          <button onClick={handleDownloadKey} className="btn btn-small">
            Download Key
          </button>
          {pemUrl && (
            <a className="btn btn-small" href={pemUrl} download={pemFilename || ''}>
              Download Key (server)
            </a>
          )}
        </div>
      )}
    </div>
  );
};

export default EmbedPage;