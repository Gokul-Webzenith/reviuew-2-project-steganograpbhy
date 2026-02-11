import base64
from typing import Tuple, Dict, Any
from Crypto.Cipher import AES, PKCS1_OAEP, Blowfish, Salsa20, ChaCha20
from Crypto.PublicKey import RSA
from Crypto.Random import get_random_bytes
from Crypto.Util.Padding import pad, unpad
from Crypto.Protocol.KDF import PBKDF2
from Crypto.Hash import SHA256, HMAC
import re

class CryptoHandler:
    def __init__(self):
        self.supported_methods = {
            'AES-256': self._aes_encrypt,
            'RSA-2048': self._rsa_encrypt
        }
        self.decrypt_methods = {
            'AES-256': self._aes_decrypt,
            'RSA-2048': self._rsa_decrypt
        }

        # Add symmetric ciphers
        self.supported_methods.update({
            'Blowfish': self._blowfish_encrypt,
            'Salsa20': self._salsa20_encrypt,
            'ChaCha20': self._chacha20_encrypt,
        })
        self.decrypt_methods.update({
            'Blowfish': self._blowfish_decrypt,
            'Salsa20': self._salsa20_decrypt,
            'ChaCha20': self._chacha20_decrypt,
        })

    def encrypt(self, data: bytes, methods: list, params: Dict[str, Any]) -> Tuple[bytes, Dict[str, Any]]:
        """
        Encrypt data using multiple encryption methods in sequence.
        
        Args:
            data: The data to encrypt
            methods: List of encryption methods to apply in sequence
            params: Dictionary containing encryption parameters
            
        Returns:
            Tuple of (encrypted_data, metadata) where metadata contains all encryption parameters
        """
        if not isinstance(methods, list):
            methods = [methods]
            
        encrypted_data = data
        all_metadata = {'encryption_chain': []}
        
        for method in methods:
            if method not in self.supported_methods:
                raise ValueError(f"Unsupported encryption method: {method}")
                
            # Create a copy of params to avoid modifying the original
            method_params = params.copy()
            
            # Encrypt the data with the current method
            encrypted_data, method_meta = self.supported_methods[method](encrypted_data, method_params)
            
            # Store the method and its metadata
            all_metadata['encryption_chain'].append({
                'method': method,
                'params': method_meta
            })
            
            # If this method generated a key, make it available for the next method
            if 'key' in method_meta and method_meta['key']:
                method_params['key'] = method_meta['key']
                
        return encrypted_data, all_metadata

    def decrypt(self, ciphertext: bytes, params: Dict[str, Any], meta: Dict[str, Any]) -> bytes:
        """
        Decrypt data that was encrypted with multiple encryption methods.
        
        Args:
            ciphertext: The encrypted data
            params: Dictionary containing decryption parameters
            meta: Metadata containing the encryption chain information
            
        Returns:
            Decrypted data
        """
        if 'encryption_chain' not in meta or not meta['encryption_chain']:
            raise ValueError("No encryption chain found in metadata")
            
        decrypted_data = ciphertext
        
        # Process encryption chain in reverse order
        for method_info in reversed(meta['encryption_chain']):
            method = method_info['method']
            method_meta = method_info['params']
            
            if method not in self.decrypt_methods:
                raise ValueError(f"Unsupported decryption method: {method}")
                
            # Create a copy of params to avoid modifying the original
            method_params = params.copy()
            
            # If the method expects a key from metadata, add it to params
            if 'key' in method_meta and method_meta['key']:
                method_params['key'] = method_meta['key']
                
            # Decrypt the data with the current method
            decrypted_data = self.decrypt_methods[method](
                decrypted_data, 
                method_params, 
                method_meta
            )
            
        return decrypted_data

    def _aes_encrypt(self, data: bytes, params: Dict[str, Any]) -> Tuple[bytes, Dict[str, Any]]:
        if 'password' in params and params.get('password'):
            salt = get_random_bytes(32)
            key = PBKDF2(params['password'].encode(), salt, 32, count=1000000, hmac_hash_module=SHA256)
            key_b64, salt_b64 = None, base64.b64encode(salt).decode()
        else:
            key = get_random_bytes(32)
            key_b64, salt_b64 = base64.b64encode(key).decode(), None
        iv = get_random_bytes(12)
        cipher = AES.new(key, AES.MODE_GCM, nonce=iv)
        ciphertext, tag = cipher.encrypt_and_digest(data)
        meta = {'alg': 'AES-256-GCM', 'key': key_b64, 'salt': salt_b64, 'iv': base64.b64encode(iv).decode(), 'tag_length': len(tag)}
        return ciphertext + tag, meta

    def _aes_decrypt(self, ciphertext_with_tag: bytes, params: Dict[str, Any], meta: Dict[str, Any]) -> bytes:
        if meta.get('key'):
            key = base64.b64decode(meta['key'])
        elif 'password' in params and params.get('password'):
            salt = base64.b64decode(meta['salt'])
            key = PBKDF2(params['password'].encode(), salt, 32, count=1000000, hmac_hash_module=SHA256)
        else:
            raise ValueError("AES password is required for decryption.")
        iv = base64.b64decode(meta['iv'])
        tag_length = meta['tag_length']
        ciphertext, tag = ciphertext_with_tag[:-tag_length], ciphertext_with_tag[-tag_length:]
        cipher = AES.new(key, AES.MODE_GCM, nonce=iv)
        return cipher.decrypt_and_verify(ciphertext, tag)

    # -------------------- Blowfish (CBC) --------------------
    def _blowfish_encrypt(self, data: bytes, params: Dict[str, Any]) -> Tuple[bytes, Dict[str, Any]]:
        # key: derived from password or random
        if 'password' in params and params.get('password'):
            salt = get_random_bytes(32)
            key = PBKDF2(params['password'].encode(), salt, 32, count=1000000, hmac_hash_module=SHA256)
            salt_b64 = base64.b64encode(salt).decode()
        else:
            key = get_random_bytes(32)
            salt_b64 = None
        iv = get_random_bytes(8)
        cipher = Blowfish.new(key, Blowfish.MODE_CBC, iv)
        ciphertext = cipher.encrypt(pad(data, Blowfish.block_size))
        meta = {'alg': 'Blowfish-CBC', 'salt': salt_b64, 'iv': base64.b64encode(iv).decode()}
        return ciphertext, meta

    def _blowfish_decrypt(self, ciphertext: bytes, params: Dict[str, Any], meta: Dict[str, Any]) -> bytes:
        if meta.get('key'):
            key = base64.b64decode(meta['key'])
        elif 'password' in params and params.get('password'):
            salt = base64.b64decode(meta['salt'])
            key = PBKDF2(params['password'].encode(), salt, 32, count=1000000, hmac_hash_module=SHA256)
        else:
            # No key available
            raise ValueError('Blowfish password or key required for decryption.')
        iv = base64.b64decode(meta['iv'])
        cipher = Blowfish.new(key, Blowfish.MODE_CBC, iv)
        return unpad(cipher.decrypt(ciphertext), Blowfish.block_size)

    # -------------------- Salsa20 --------------------
    def _salsa20_encrypt(self, data: bytes, params: Dict[str, Any]) -> Tuple[bytes, Dict[str, Any]]:
        # Derive separate encryption and MAC keys so we can detect wrong passwords.
        if 'password' in params and params.get('password'):
            salt = get_random_bytes(32)
            key_material = PBKDF2(
                params['password'].encode(),
                salt,
                64,
                count=1000000,
                hmac_hash_module=SHA256,
            )
            salt_b64 = base64.b64encode(salt).decode()
            raw_key_b64 = None
        else:
            # If no password is provided, generate random key material.
            # We include it in metadata so the chain can still be decrypted if wrapped by another layer.
            key_material = get_random_bytes(64)
            salt_b64 = None
            raw_key_b64 = base64.b64encode(key_material).decode()

        enc_key = key_material[:32]
        mac_key = key_material[32:]

        cipher = Salsa20.new(key=enc_key)
        nonce = cipher.nonce
        ciphertext = cipher.encrypt(data)

        mac = HMAC.new(mac_key, digestmod=SHA256)
        mac.update(nonce)
        mac.update(ciphertext)
        tag = mac.digest()

        meta = {
            'alg': 'Salsa20',
            'salt': salt_b64,
            'nonce': base64.b64encode(nonce).decode(),
            'tag': base64.b64encode(tag).decode(),
        }
        if raw_key_b64:
            meta['key'] = raw_key_b64
        return ciphertext, meta

    def _salsa20_decrypt(self, ciphertext: bytes, params: Dict[str, Any], meta: Dict[str, Any]) -> bytes:
        if meta.get('key'):
            key_material = base64.b64decode(meta['key'])
        elif 'password' in params and params.get('password'):
            salt_b64 = meta.get('salt')
            if not salt_b64:
                raise ValueError('Missing salt for Salsa20 password-based decryption.')
            salt = base64.b64decode(salt_b64)
            key_material = PBKDF2(
                params['password'].encode(),
                salt,
                64,
                count=1000000,
                hmac_hash_module=SHA256,
            )
        else:
            raise ValueError('Salsa20 password or key required for decryption.')

        nonce = base64.b64decode(meta['nonce'])
        enc_key = key_material[:32]
        mac_key = key_material[32:]

        expected_tag_b64 = meta.get('tag')
        if not expected_tag_b64:
            raise ValueError('Missing authentication tag for Salsa20. Please re-embed using the updated backend.')

        expected_tag = base64.b64decode(expected_tag_b64)
        mac = HMAC.new(mac_key, digestmod=SHA256)
        mac.update(nonce)
        mac.update(ciphertext)
        try:
            mac.verify(expected_tag)
        except ValueError:
            raise ValueError('Authentication failed for Salsa20 (wrong password/key or corrupted data).')

        cipher = Salsa20.new(key=enc_key, nonce=nonce)
        return cipher.decrypt(ciphertext)

    # -------------------- ChaCha20 --------------------
    def _chacha20_encrypt(self, data: bytes, params: Dict[str, Any]) -> Tuple[bytes, Dict[str, Any]]:
        # Derive separate encryption and MAC keys so we can detect wrong passwords.
        if 'password' in params and params.get('password'):
            salt = get_random_bytes(32)
            key_material = PBKDF2(
                params['password'].encode(),
                salt,
                64,
                count=1000000,
                hmac_hash_module=SHA256,
            )
            salt_b64 = base64.b64encode(salt).decode()
            raw_key_b64 = None
        else:
            key_material = get_random_bytes(64)
            salt_b64 = None
            raw_key_b64 = base64.b64encode(key_material).decode()

        enc_key = key_material[:32]
        mac_key = key_material[32:]

        cipher = ChaCha20.new(key=enc_key)
        nonce = cipher.nonce
        ciphertext = cipher.encrypt(data)

        mac = HMAC.new(mac_key, digestmod=SHA256)
        mac.update(nonce)
        mac.update(ciphertext)
        tag = mac.digest()

        meta = {
            'alg': 'ChaCha20',
            'salt': salt_b64,
            'nonce': base64.b64encode(nonce).decode(),
            'tag': base64.b64encode(tag).decode(),
        }
        if raw_key_b64:
            meta['key'] = raw_key_b64
        return ciphertext, meta

    def _chacha20_decrypt(self, ciphertext: bytes, params: Dict[str, Any], meta: Dict[str, Any]) -> bytes:
        if meta.get('key'):
            key_material = base64.b64decode(meta['key'])
        elif 'password' in params and params.get('password'):
            salt_b64 = meta.get('salt')
            if not salt_b64:
                raise ValueError('Missing salt for ChaCha20 password-based decryption.')
            salt = base64.b64decode(salt_b64)
            key_material = PBKDF2(
                params['password'].encode(),
                salt,
                64,
                count=1000000,
                hmac_hash_module=SHA256,
            )
        else:
            raise ValueError('ChaCha20 password or key required for decryption.')

        nonce = base64.b64decode(meta['nonce'])
        enc_key = key_material[:32]
        mac_key = key_material[32:]

        expected_tag_b64 = meta.get('tag')
        if not expected_tag_b64:
            raise ValueError('Missing authentication tag for ChaCha20. Please re-embed using the updated backend.')

        expected_tag = base64.b64decode(expected_tag_b64)
        mac = HMAC.new(mac_key, digestmod=SHA256)
        mac.update(nonce)
        mac.update(ciphertext)
        try:
            mac.verify(expected_tag)
        except ValueError:
            raise ValueError('Authentication failed for ChaCha20 (wrong password/key or corrupted data).')

        cipher = ChaCha20.new(key=enc_key, nonce=nonce)
        return cipher.decrypt(ciphertext)

    def _rsa_encrypt(self, data: bytes, params: Dict[str, Any]) -> Tuple[bytes, Dict[str, Any]]:
        # If caller provided a public key, normalize it. Otherwise generate a keypair
        generated = False
        if 'public_key' not in params or not params['public_key']:
            # generate a keypair and keep the private key in params so caller can retrieve it
            key_pair = RSA.generate(2048)
            params['private_key'] = key_pair.export_key().decode()
            params['public_key'] = key_pair.publickey().export_key().decode()
            generated = True
        else:
            # Normalize common PEM formats (single-line, escaped newlines, or raw base64)
            params['public_key'] = self._normalize_pem(params['public_key'], expected_type='PUBLIC KEY')
        session_key = get_random_bytes(32)
        iv = get_random_bytes(16)
        cipher_aes = AES.new(session_key, AES.MODE_CBC, iv)
        encrypted_data = cipher_aes.encrypt(pad(data, AES.block_size))
        try:
            public_key = RSA.import_key(params['public_key'])
        except (ValueError, IndexError, TypeError) as e:
            raise ValueError(
                "Invalid public key format. Please provide a PEM-formatted public key (-----BEGIN PUBLIC KEY-----...-----END PUBLIC KEY-----). Ensure you pasted the full PEM including header/footer."
            )
        cipher_rsa = PKCS1_OAEP.new(public_key)
        encrypted_session_key = cipher_rsa.encrypt(session_key)
        # Include generated private key in metadata only if we generated the pair here
        meta = {'alg': 'RSA-2048-hybrid', 'pub_key': params.get('public_key'), 'iv': base64.b64encode(iv).decode(), 'aes_key_len': len(encrypted_session_key)}
        if generated and params.get('private_key'):
            meta['priv_key'] = params.get('private_key')
        return encrypted_session_key + encrypted_data, meta

    def _rsa_decrypt(self, ciphertext: bytes, params: Dict[str, Any], meta: Dict[str, Any]) -> bytes:
        if 'private_key' not in params or not params['private_key']:
            raise ValueError('Private key must be provided for RSA decryption.')
        # Normalize private key PEM before import
        params['private_key'] = self._normalize_pem(params['private_key'], expected_type='PRIVATE KEY')
        if 'aes_key_len' not in meta:
            raise ValueError('Missing aes_key_len in metadata for RSA decryption.')
        try:
            private_key = RSA.import_key(params['private_key'])
        except (ValueError, IndexError, TypeError):
            raise ValueError('Invalid private key format. Please provide a PEM-formatted private key (-----BEGIN PRIVATE KEY-----...-----END PRIVATE KEY-----).')
        aes_key_len = int(meta['aes_key_len'])
        if aes_key_len <= 0 or aes_key_len >= len(ciphertext):
            raise ValueError('Invalid aes_key_len in metadata; cannot slice encrypted payload.')
        encrypted_session_key, encrypted_data = ciphertext[:aes_key_len], ciphertext[aes_key_len:]
        cipher_rsa = PKCS1_OAEP.new(private_key)
        session_key = cipher_rsa.decrypt(encrypted_session_key)
        iv = base64.b64decode(meta['iv'])
        cipher_aes = AES.new(session_key, AES.MODE_CBC, iv)
        return unpad(cipher_aes.decrypt(encrypted_data), AES.block_size)

    def _normalize_pem(self, pem_str: str, expected_type: str = None) -> str:
        """
        Normalize common user-supplied PEM formats into a proper PEM block string.
        Accepts:
         - Proper multi-line PEMs (returned unchanged)
         - Single-line PEMs where newlines were stripped
         - Escaped-newline PEMs (with literal "\n" sequences)
         - Raw base64 content (will be wrapped with BEGIN/END headers if expected_type provided)
        expected_type: 'PUBLIC KEY' or 'PRIVATE KEY' (optional)
        """
        if not isinstance(pem_str, str):
            raise ValueError('PEM must be a string.')

        s = pem_str.strip()
        # If string contains literal '\n' sequences, unescape them
        if "\\n" in s:
            s = s.replace('\\r\\n', '\n').replace('\\r', '\n').replace('\\n', '\n')

        # If it already contains BEGIN/END, normalize surrounding whitespace and return
        if re.search(r"-----BEGIN [A-Z ]+-----", s) and re.search(r"-----END [A-Z ]+-----", s):
            # Ensure proper newlines between header, body and footer
            header_match = re.search(r"(-----BEGIN [A-Z ]+-----)", s)
            footer_match = re.search(r"(-----END [A-Z ]+-----)", s)
            header = header_match.group(1)
            footer = footer_match.group(1)
            body = s.split(header)[1].split(footer)[0]
            body = ''.join(body.split())
            # insert 64-char line breaks for readability
            wrapped = '\n'.join([body[i:i+64] for i in range(0, len(body), 64)])
            return f"{header}\n{wrapped}\n{footer}\n"

        # If it looks like base64 (only base64 chars), wrap with expected header/footer
        base64_candidate = re.sub(r"\s+", "", s)
        if expected_type and re.fullmatch(r"[A-Za-z0-9+/=]+", base64_candidate):
            wrapped = '\n'.join([base64_candidate[i:i+64] for i in range(0, len(base64_candidate), 64)])
            return f"-----BEGIN {expected_type}-----\n{wrapped}\n-----END {expected_type}-----\n"

        # Last resort: if user pasted something weird, try to locate PEM body and wrap
        body_only = re.sub(r"[^A-Za-z0-9+/=]", "", s)
        if expected_type and re.fullmatch(r"[A-Za-z0-9+/=]+", body_only):
            wrapped = '\n'.join([body_only[i:i+64] for i in range(0, len(body_only), 64)])
            return f"-----BEGIN {expected_type}-----\n{wrapped}\n-----END {expected_type}-----\n"

        # Could not normalize
        raise ValueError('Could not normalize PEM key. Please paste a valid PEM block including BEGIN/END lines.')