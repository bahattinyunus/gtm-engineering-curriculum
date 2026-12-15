# 5.1. Kriptografik E-posta Kimlik Doğrulama (SPF, DKIM, DMARC, BIMI, MTA-STS)

> *"SMTP protokolü 1982'de güvenilir akademik ağlar için tasarlandı; yerleşik hiçbir kimlik doğrulama katmanı yoktu. Bugün bir GTM sisteminin gönderdiği her e-posta, alıcı sunucuların kriptografik ve DNS tabanlı doğrulama duvarından geçmek zorundadır."*

---

## 1. E-posta Kimlik Doğrulama Zinciri (Trust Chain)

Alıcı posta sunucuları (Google Workspace, Microsoft Exchange Online, Mimecast, Proofpoint) gelen bir e-postayı Birincil Gelen Kutusu'na (Primary Inbox), Spam'e veya doğrudan `550 Reject` reddine yönlendirirken beş tamamlayıcı protokolü doğrular:

```text
[Gönderici MTA] ──(TLS + MTA-STS)──► [Alıcı MTA]
      │                                   │
      │ 1. Envelope FROM (Return-Path)    ├─► DNS TXT (SPF): IP yetkili mi?
      │ 2. DKIM-Signature Header          ├─► DNS TXT (DKIM): Kriptografik imza geçerli mi?
      │ 3. Header From: domain            ├─► DNS TXT (DMARC): SPF veya DKIM hizalı (aligned) mı?
      │                                   ├─► DNS TXT (BIMI): Doğrulanmış marka logosu (VMC) var mı?
      ▼                                   ▼
   [İleti Gövdesi]                  [Karar: Inbox / Quarantine / Reject]
```

2024 itibarıyla Google ve Yahoo'nun zorunlu gönderici kuralları gereği; SPF, DKIM ve DMARC yapılandırması eksik veya hatalı olan alan adları toplu gönderimde doğrudan reddedilir veya spam klasörüne yönlendirilir.

---

## 2. SPF (Sender Policy Framework — RFC 7208)

SPF, bir alan adı adına hangi IP adreslerinin veya posta sunucularının e-posta göndermeye yetkili olduğunu DNS `TXT` kaydıyla ilan eder. Alıcı sunucu, SMTP zarfındaki **`MAIL FROM` (Return-Path)** alan adının SPF kaydını sorgular.

### 2.1. Kritik Mühendislik Kısıtı: 10 DNS Sorgu Limiti
RFC 7208'e göre SPF değerlendirmesi sırasında `include`, `a`, `mx`, `ptr`, `exists` ve `redirect` mekanizmaları toplamda **en fazla 10 DNS sorgusu** yapabilir. 11. sorguda alıcı sunucu **`PermError`** döner ve SPF doğrulaması çöker.

### 2.2. Üretim Düzeyi DNS Örneği

```dns
; DOĞRU: Temiz, 10 sorgu limitinin altında ve sıkı (-all) politika
get-acme.com.  3600  IN  TXT  "v=spf1 include:_spf.google.com include:spf.protection.outlook.com -all"

; YANLIŞ (Anti-Desen): +all herkese izin verir; ?all nötr bırakır; iki ayrı v=spf1 kaydı PermError üretir
; get-acme.com. 3600 IN TXT "v=spf1 include:_spf.google.com ~all"
; get-acme.com. 3600 IN TXT "v=spf1 include:sendgrid.net ~all"
```

* `~all` (SoftFail): Yetkisiz IP'leri şüpheli işaretle ama hemen reddetme (geçiş aşaması).
* `-all` (HardFail): Yalnızca listedeki IP'leri kabul et, diğerlerini reddet (üretim standardı).

---

## 3. DKIM (DomainKeys Identified Mail — RFC 6376)

SPF, iletinin yönlendirme (forwarding) sırasında bozulmasına karşı kırılgandır (IP değiştiği için SPF düşer). **DKIM**, iletinin başlıklarını (`From`, `Subject`, `Date`, `Message-ID`) ve gövde özetini (SHA-256 hash) göndericinin **özel anahtarı (private key)** ile imzalar; alıcı sunucu DNS'te yayımlanan **açık anahtarla (public key)** imzayı doğrular.

### 3.1. RSA-2048 ve Ed25519 Anahtar Seçimi ve Rotasyonu
* **RSA-1024 artık güvensizdir** ve birçok kurumsal filtre tarafından düşük itibarlı sayılır. Minimum standart **RSA-2048**'dir.
* **Ed25519 (RFC 8463):** Çok daha kısa anahtar boyutu ve hızlı doğrulama sunar; ancak eski MTA'larda tam destek olmadığı için **çift imzalama (dual-signing: RSA-2048 + Ed25519)** en güvenli yaklaşımdır.
* **Anahtar Rotasyonu (90–180 Gün):** Zero-downtime rotasyon için yeni selector (`s2026q2._domainkey`) DNS'e eklenir, 48 saat DNS yayılımı beklenir, MTA yeni selector ile imzalamaya geçer, eski selector (`s2026q1._domainkey`) 7 gün sonra kaldırılır.

### 3.2. DKIM DNS Zone Kaydı

```dns
; RSA-2048 DKIM Açık Anahtar Kaydı (255 bayttan uzun TXT kayıtları tırnaklı parçalara bölünür)
s2026q2._domainkey.get-acme.com. 3600 IN TXT (
    "v=DKIM1; k=rsa; t=s; "
    "p=MIIBIjANBgkqhkiG9w0BAQEFAAOCAQ8AMIIBCgKCAQEA2x7k8v..."
    "9fQIDAQAB"
)

; Ed25519 İkincil DKIM Anahtarı (Dual-Signing)
ed2026q2._domainkey.get-acme.com. 3600 IN TXT "v=DKIM1; k=ed25519; p=11qYAYKxCrfVS/7TyWQHOg7hcvPapiMlrwIaaPcHURo="
```

---

## 4. DMARC (RFC 7489) ve Hizalama Modları (Alignment)

SPF ve DKIM tek başlarına kimlik sahteciliğini (spoofing) engellemez; çünkü bir saldırgan kendi alan adıyla geçerli SPF/DKIM üretip e-postanın görünür **`Header From:`** alanına sizin alan adınızı yazabilir.

**DMARC**, `Header From:` alan adının **SPF (`Return-Path`)** veya **DKIM (`d=` etiketi)** alan adıyla **hizalı (aligned)** olmasını zorunlu kılar ve başarısızlıkta ne yapılacağını belirtir.

### 4.1. Hizalama Modları (Relaxed vs. Strict)

| Mod | Etiket | Kural | Örnek (`From: sales@get-acme.com`) | Sonuç |
| :--- | :--- | :--- | :--- | :--- |
| **Relaxed (Gevşek)** | `adkim=r; aspf=r` | Aynı kurumsal kök alan adı (organizational domain) yeterli | `DKIM d=mail.get-acme.com` | **PASS** |
| **Strict (Katı)** | `adkim=s; aspf=s` | Birebir tam alan adı eşleşmesi zorunlu | `DKIM d=mail.get-acme.com` | **FAIL** |

### 4.2. Kademeli DMARC Geçiş Yol Haritası (`none` → `quarantine` → `reject`)

Yeni bir alan adında doğrudan `p=reject` açmak, unutulmuş bir üçüncü taraf servisin (örn. fatura veya destek sistemi) e-postalarını sessizce yok edebilir. Güvenli dağıtım 3 fazda yapılır:

```dns
; FAZ 1 (1-2. Hafta): İzleme — Hiçbir ileti engellenmez, günlük XML (RUA) raporları toplanır
_dmarc.get-acme.com. 3600 IN TXT "v=DMARC1; p=none; rua=mailto:dmarc-agg@acme.com; ruf=mailto:dmarc-forensic@acme.com; fo=1; adkim=r; aspf=r;"

; FAZ 2 (3-4. Hafta): Karantina — Hizalamayı geçemeyenlerin önce %25'i, sonra %100'ü spam'e düşer
_dmarc.get-acme.com. 3600 IN TXT "v=DMARC1; p=quarantine; pct=25; rua=mailto:dmarc-agg@acme.com; adkim=s; aspf=s;"

; FAZ 3 (Üretim): Tam Koruma — Yetkisiz tüm gönderimler alıcı kapısında reddedilir
_dmarc.get-acme.com. 3600 IN TXT "v=DMARC1; p=reject; sp=reject; pct=100; rua=mailto:dmarc-agg@acme.com; adkim=s; aspf=s;"
```

---

## 5. BIMI ve MTA-STS (İleri Güven Katmanları)

### 5.1. BIMI (Brand Indicators for Message Identification)
DMARC politikası `p=quarantine` (`pct=100`) veya `p=reject` olan alan adlarında, alıcı gelen kutusunda (Gmail, Apple Mail, Yahoo) doğrulanmış kurumsal marka logosunun görünmesini sağlar. Ticari marka tescili ve **VMC (Verified Mark Certificate)** gerektirir:

```dns
default._bimi.acme.com. 3600 IN TXT "v=BIMI1; l=https://acme.com/brand/logo-tiny-ps.svg; a=https://acme.com/brand/vmc.pem;"
```

### 5.2. MTA-STS (RFC 8461) ve TLS-RPT (RFC 8460)
Standart SMTP'de `STARTTLS` fırsatçıdır (opportunistic); bir ortadaki adam (MitM) saldırısı TLS'yi düz metne düşürebilir (downgrade attack). **MTA-STS**, alıcı sunucunun yalnızca geçerli sertifikalı TLS bağlantısını kabul ettiğini HTTPS üzerinden ilan eder:

```dns
_mta-sts.acme.com.    3600 IN TXT "v=STSv1; id=20260415T120000Z;"
_smtp._tls.acme.com.  3600 IN TXT "v=TLSRPTv1; rua=mailto:tls-rpt@acme.com;"
```

`https://mta-sts.acme.com/.well-known/mta-sts.txt` dosya içeriği:

```text
version: STSv1
mode: enforce
mx: aspmx.l.google.com
mx: *.aspmx.l.google.com
max_age: 604800
```

---

## 6. Otomatik DNS Sağlık Denetimi (Automated DNS Health Check)

Onlarca ikincil alan adını (Modül 5.2) yöneten bir GTM mühendisi, DNS kayıtlarını manuel kontrol edemez. CI/CD veya zamanlanmış cron işiyle çalışan otomatik bir denetleyici her gün tüm alan adlarını tarar:

```python
from __future__ import annotations
import dns.resolver
from dataclasses import dataclass, field

@dataclass
class DomainAuthReport:
    domain: str
    spf_ok: bool = False
    spf_lookup_count: int = 0
    dkim_ok: bool = False
    dmarc_policy: str | None = None
    mta_sts_ok: bool = False
    errors: list[str] = field(default_factory=list)

def get_txt_records(qname: str) -> list[str]:
    try:
        answers = dns.resolver.resolve(qname, "TXT", lifetime=5.0)
        return ["".join(s.decode("utf-8") for s in r.strings) for r in answers]
    except Exception:
        return []

def count_spf_lookups(domain: str, depth: int = 0) -> int:
    if depth > 10:
        return 11
    txts = [r for r in get_txt_records(domain) if r.startswith("v=spf1")]
    if not txts:
        return 0
    tokens = txts[0].split()
    count = 0
    for tok in tokens:
        if tok.startswith("include:"):
            count += 1 + count_spf_lookups(tok.split(":", 1)[1], depth + 1)
        elif tok.split(":")[0] in ("a", "mx", "ptr", "exists", "redirect"):
            count += 1
    return count

def audit_domain_auth(domain: str, dkim_selector: str = "google") -> DomainAuthReport:
    report = DomainAuthReport(domain=domain)

    # 1. SPF kontrolü
    spf_records = [r for r in get_txt_records(domain) if r.startswith("v=spf1")]
    if len(spf_records) != 1:
        report.errors.append(f"SPF_RECORD_COUNT_INVALID:{len(spf_records)}")
    else:
        lookups = count_spf_lookups(domain)
        report.spf_lookup_count = lookups
        has_strict_all = spf_records[0].endswith("-all") or spf_records[0].endswith("~all")
        report.spf_ok = (lookups <= 10) and has_strict_all
        if lookups > 10:
            report.errors.append(f"SPF_LOOKUP_LIMIT_EXCEEDED:{lookups}")

    # 2. DKIM kontrolü
    dkim_records = get_txt_records(f"{dkim_selector}._domainkey.{domain}")
    report.dkim_ok = any("v=DKIM1" in r and "p=" in r for r in dkim_records)
    if not report.dkim_ok:
        report.errors.append(f"DKIM_MISSING_FOR_SELECTOR:{dkim_selector}")

    # 3. DMARC kontrolü
    dmarc_records = [r for r in get_txt_records(f"_dmarc.{domain}") if r.startswith("v=DMARC1")]
    if len(dmarc_records) == 1:
        for part in dmarc_records[0].split(";"):
            kv = part.strip()
            if kv.startswith("p="):
                report.dmarc_policy = kv.split("=", 1)[1]
    else:
        report.errors.append("DMARC_MISSING_OR_DUPLICATE")

    # 4. MTA-STS kontrolü
    sts_records = get_txt_records(f"_mta-sts.{domain}")
    report.mta_sts_ok = any("v=STSv1" in r for r in sts_records)

    return report
```

---

## 7. Mühendislik Kontrol Listesi

- [ ] **Tekil SPF Kaydı:** Her gönderim alan adında tam olarak 1 adet `v=spf1` kaydı bulunuyor ve özyinelemeli DNS sorgu sayısı $\le 10$.
- [ ] **Güçlü DKIM Anahtarları:** Tüm alan adlarında en az RSA-2048 (tercihen Ed25519 eş imzalı) DKIM aktif ve 180 günlük rotasyon takvimi tanımlı.
- [ ] **DMARC Uygulaması:** Ana kurumsal alan adı `p=reject`, aktif outbound alan adları en az `p=quarantine` veya `p=reject` seviyesinde; `rua=` adresine gelen XML raporları günlük ayrıştırılıyor.
- [ ] **Özel Takip Alan Adı (Custom Tracking Domain):** Açılma/tıklama izleme kullanılıyorsa (soğuk e-postada kapalı tutulması önerilir), paylaşımlı SaaS alan adı yerine CNAME ile hizalanmış özel alan adı kullanılıyor.
- [ ] **Otomatik Sağlık İzleme:** `audit_domain_auth` betiği günde en az bir kez tüm alan adlarını tarıyor; `SPF/DKIM/DMARC` hatası tespit edilen alan adında gönderim kuyruğu otomatik durduruluyor (circuit breaker).
