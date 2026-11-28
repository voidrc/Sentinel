package report

import (
	"crypto/aes"
	"crypto/cipher"
	"crypto/rand"
	"crypto/sha256"
	"encoding/base64"
	"fmt"
)

// EncryptContact encrypts an optional contact string with AES-256-GCM.
// The key is SHA-256(keyMaterial); ciphertext is base64(nonce‖ct).
// Returns "" for empty contact or empty key material (contact dropped).
func EncryptContact(contact, keyMaterial string) (string, error) {
	if contact == "" {
		return "", nil
	}
	if keyMaterial == "" {
		return "", fmt.Errorf("contact provided but REPORT_CONTACT_KEY unset")
	}
	key := sha256.Sum256([]byte(keyMaterial))
	block, err := aes.NewCipher(key[:])
	if err != nil {
		return "", err
	}
	gcm, err := cipher.NewGCM(block)
	if err != nil {
		return "", err
	}
	nonce := make([]byte, gcm.NonceSize())
	if _, err := rand.Read(nonce); err != nil {
		return "", err
	}
	ct := gcm.Seal(nonce, nonce, []byte(contact), nil)
	return base64.StdEncoding.EncodeToString(ct), nil
}
