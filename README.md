# itu-antigravity

**İstanbul Teknik Üniversitesi (İTÜ)** için sıfırdan geliştirilmiş, açık kaynaklı **Antigravity eklentisi ve MCP sunucusu**.  
Tek bir eklentiyle **İTÜ Ninova**, **İTÜ OBS / Kepler (salt-okunur)** ve **İTÜMail** servislerine güvenli şekilde bağlanır.

> *Not: Resmi bir İTÜ Bilgi İşlem Daire Başkanlığı ürünü değildir; topluluk tarafından geliştirilmiş açık kaynaklı bir araçtır.*

---

## Özellikler

### İTÜ Ninova (`ninova.itu.edu.tr`)
- Aktif dönem derslerini listeleme (`ninova_list_courses`)
- Genel ve ders bazlı duyuruları çekme (`ninova_get_announcements`)
- Ödev listesi, son teslim tarihleri ve ödev detaylarını görüntüleme (`ninova_list_assignments`, `ninova_get_assignment_detail`)
- Sınıf Dosyaları (`SinifDosyalari`) ve Ders Dosyaları (`DersDosyalari`) klasörlerinde gezinme (`ninova_list_files`)
- PDF, PPTX, DOCX, ZIP dosyalarını yerel diske (`~/Documents/ITU/Ninova/<Ders>/`) indirme (`ninova_download_file`) — Antigravity indirilen dosyaları doğrudan okuyup özetleyebilir

### İTÜ OBS / Kepler (`obs.itu.edu.tr` — Salt-Okunur)
- Öğrenci profili, bölüm, danışman ve GANO bilgisi (`obs_get_profile`)
- Kayıtlı dersler ve CRN'ler (`obs_get_courses`)
- Haftalık ders programı (`obs_get_schedule`)
- Dönem içi notlar ve transkript (`obs_get_grades`, `obs_get_transcript`)
- **Giriş gerektirmeyen** herkese açık bölüm ders programı arama (`obs_search_course_schedule`, ör. `BLG`, `MAT`, `FIZ`)
- Güvenlik nedeniyle ders ekleme/bırakma gibi hiçbir yazma işlemi **bulunmaz**

### İTÜMail (`@itu.edu.tr` — IMAP & SMTP)
- Klasör ve e-posta listeleme (okunmamış filtresiyle, mesajı okundu işaretlemeden) (`mail_list_folders`, `mail_list_messages`)
- Gönderen, konu, tarih ve metin bazlı arama (`mail_search`)
- E-posta içeriği okuma ve ekleri yerel diske indirme (`mail_read_message`, `mail_download_attachment`)
- **Onay korumalı mail gönderme** (`mail_send`): `confirm=true` verilmeden asla göndermez; önce önizleme döner

---

## Güvenlik Modeli

- **Şifreler asla düz metin dosyada veya sohbet geçmişinde saklanmaz.**
- macOS'ta doğrudan yerel **Keychain** (`/usr/bin/security`), Windows/Linux'ta opsiyonel `keyring` (`pip install 'itu-antigravity[keyring]'`) kullanılır.
- Oturum çerezleri yalnızca `~/.config/itu-antigravity/cookies.json` dosyasında `0600` (sadece kullanıcı okuyabilir) izniyle tutulur.
- `girisv3` CAPTCHA veya 2FA isterse araç bunu asla atlatmaya çalışmaz; tarayıcıda giriş yaptıktan sonra `itu-antigravity import-cookies` ile oturum çerezinizi aktarabilirsiniz.

---

## Kurulum

### 1. Hızlı Kurulum (macOS / Linux)

```bash
git clone https://github.com/<kullanici-adin>/itu-antigravity.git
cd itu-antigravity
chmod +x scripts/install.sh
./scripts/install.sh
```

### 2. Manuel Kurulum

```bash
python3 -m venv .venv
source .venv/bin/activate
pip install -e .
# Windows / Linux için önerilen ek paket:
# pip install -e ".[keyring]"
```

Ardından eklentiyi Antigravity'ye tanıtmak için `~/.gemini/config/plugins/itu/` klasörüne kopyalayın veya `scripts/install.sh` kullanın.

### 3. İTÜ Hesabını Kaydet (Tek Seferlik)

Terminalde şu komutu çalıştırın (şifre ekranda görünmez ve doğrudan Keychain'e kaydedilir):

```bash
itu-antigravity login
```

Bağlantıyı test edin:

```bash
itu-antigravity test
```

---

## CLI Komutları

```bash
itu-antigravity login                            # İTÜ bilgilerini Keychain'e kaydet
itu-antigravity status                           # Hesap ve önbellek durumunu göster
itu-antigravity test --service all               # Mail + Ninova + OBS bağlantısını test et
itu-antigravity test --service mail              # Sadece İTÜMail'i test et
itu-antigravity import-cookies --domain ninova.itu.edu.tr  # 2FA/CAPTCHA durumunda çerez aktar
itu-antigravity debug ninova                     # Ninova HTML yanıtını incele
itu-antigravity debug obs /api/ogrenci/bilgi     # OBS/Kepler API yanıtını incele
itu-antigravity logout                           # Kayıtlı bilgileri ve çerezleri sil
```

---

## Proje Yapısı

```text
itu-antigravity/
├── plugin.json             # Antigravity eklenti manifesti
├── mcp_config.json         # MCP sunucu tanımı (stdio)
├── assets/logo.svg         # Eklenti logosu
├── rules/AGENTS.md         # Güvenlik ve onay kuralları
├── skills/itu/SKILL.md     # Antigravity iş akışı rehberi
├── scripts/install.sh      # Tek komutluk kurulum betiği
├── pyproject.toml          # Python paket tanımı
├── src/itu_antigravity/
│   ├── auth.py             # Keychain + girisv3 SSO + çerez yönetimi
│   ├── config.py           # Endpoint'ler ve güvenli dosya yolu yardımcıları
│   ├── mail.py             # IMAP / SMTP İTÜMail istemcisi
│   ├── ninova.py           # Ninova HTML parser ve dosya indirici
│   ├── obs.py              # OBS / Kepler salt-okunur istemcisi
│   ├── server.py           # Saf Python MCP (JSON-RPC 2.0 stdio) sunucusu
│   └── cli.py              # Komut satırı arayüzü
└── tests/                  # Birim testleri
```

---

## Ortam Değişkenleri (Opsiyonel)

| Değişken | Varsayılan | Açıklama |
| --- | --- | --- |
| `ITU_DOWNLOAD_DIR` | `~/Documents/ITU` | Ninova ve Mail dosyalarının indirileceği ana klasör |
| `ITU_CONFIG_DIR` | `~/.config/itu-antigravity` | Profil ve çerez önbellek klasörü |
| `ITU_IMAP_HOST` / `ITU_IMAP_PORT` | `imap.itu.edu.tr` / `993` | İTÜ IMAP sunucusu |
| `ITU_SMTP_HOST` / `ITU_SMTP_PORT` | `smtp.itu.edu.tr` / `587` | İTÜ SMTP sunucusu |

---

## Geliştirme ve Test

```bash
PYTHONPATH=src python3 -m unittest discover -s tests -v
```

## Lisans

[MIT](LICENSE)
