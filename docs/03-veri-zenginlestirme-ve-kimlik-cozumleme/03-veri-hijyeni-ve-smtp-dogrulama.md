# 3.3. Veri Hijyeni ve Protokol Seviyesinde SMTP Doğrulama

> *"B2B veri tabanları yılda yaklaşık %25 ila %30 oranında çürür (data decay). Doğrulanmamış bir listeye gönderim yapmak, alan adı itibarınızı birkaç saat içinde kalıcı olarak yakmanın en hızlı yoludur."*  
> — **E-posta İletilebilirlik Mühendisliği İlkesi**

E-posta sağlayıcıları (Google Workspace, Microsoft 365, Proofpoint, Mimecast) gönderici itibarını puanlarken en ağır cezayı **Hard Bounce (kalıcı teslimat hatası — 550 User Unknown)** ve **Spam Trap** isabetlerine keser. Modern kurumsal gönderim standartlarında sağlıklı bir alan adı için geri dönme oranı (**Hard Bounce Rate**) kesinlikle **%1'in altında** (hedef: `< %0.5`) tutulmalıdır.

Bu bölümde; bir e-posta adresinin gönderim kuyruğuna girmeden önce geçmesi gereken **5 katmanlı protokol seviyesi doğrulama boru hattını**, **Catch-All (Accept-All)** sunucu tespitini, **SMTP `RCPT TO` el sıkışma analizini** ve **veri çürümesi (data decay)** yönetimini inceleyeceğiz.

---

## 1. Çok Katmanlı E-posta Doğrulama Boru Hattı

Her katman bir öncekinden daha maliyetli (ağ G/Ç ve zaman açısından) olduğundan, kontroller ucuzdan pahalıya doğru sıralanır (fail-fast):

```text
  [Aday E-posta: ali.yilmaz@acme.io]
                  │
                  ▼
  ┌─────────────────────────────────────────┐
  │ Katman 1: RFC 5322 Sözdizimi & Normaliz.│──(Geçersiz)──► INVALID (0 ms)
  └───────────────┬─────────────────────────┘
                  ▼
  ┌─────────────────────────────────────────┐
  │ Katman 2: Rol Bazlı & Tek Kullanımlık   │──(Disposable)─► INVALID (0 ms)
  │ (Disposable Domain / Role-Based Filter) │──(info@/hr@)──► RISKY_ROLE
  └───────────────┬─────────────────────────┘
                  ▼
  ┌─────────────────────────────────────────┐
  │ Katman 3: DNS MX & A Kaydı Çözümleme    │──(MX Yok)─────► INVALID (~20 ms)
  └───────────────┬─────────────────────────┘
                  ▼
  ┌─────────────────────────────────────────┐
  │ Katman 4: Catch-All (Accept-All) Testi  │
  │ (Rastgele UUID adresine SMTP RCPT TO)   │
  └───────┬─────────────────────────┬───────┘
     (250 OK: Catch-All)       (550: Normal Sunucu)
          │                         ▼
          │       ┌────────────────────────────────────┐
          │       │ Katman 5: Hedef SMTP RCPT TO Probu │
          │       │ • 250 OK        -> VERIFIED        │
          │       │ • 550/551/553   -> INVALID         │
          │       │ • 450/451/452   -> GREYLİST/RETRY  │
          │       └────────────────────────────────────┘
          ▼
   CATCH_ALL (Özel Politika: Yalnızca yüksek güvenilirlikli
   ikincil doğrulama / bounce korumalı havuzdan gönder)
```

---

## 2. SMTP El Sıkışma Protokolü (RFC 5321) Analizi

Bir e-postanın varlığını gerçek bir mesaj **göndermeden** test etmek için SMTP protokolünün `DATA` aşamasına geçmeden önceki komut dizisi yürütülür:

```text
Client  ──►  TCP Connect (Port 25) to highest-priority MX host (örn. aspmx.l.google.com)
Server  ◄──  220 mx.google.com ESMTP ready
Client  ──►  EHLO verify.sirketiniz.com
Server  ◄──  250-mx.google.com at your service
Client  ──►  MAIL FROM:<probe@verify.sirketiniz.com>
Server  ◄──  250 2.1.0 OK
Client  ──►  RCPT TO:<ali.yilmaz@acme.io>
Server  ◄──  250 2.1.5 OK                         <-- Posta kutusu mevcut (veya Catch-All)
        (veya 550 5.1.1 User does not exist)      <-- Kesinlikle geçersiz (Hard Bounce!)
        (veya 451 4.3.0 Greylisted, try again)    <-- Geçici erteleme (Retry gerekir)
Client  ──►  RSET / QUIT                          <-- DATA gönderilmeden bağlantı kapatılır
```

### SMTP Yanıt Kodlarının Sınıflandırılması

| SMTP Kodu | Anlamı | Boru Hattı Kararı |
| :--- | :--- | :--- |
| **`250` / `251`** | Alıcı kabul edildi | Catch-All değilse `VERIFIED`; Catch-All ise `CATCH_ALL` |
| **`550` / `551` / `553`** | Kullanıcı yok / Posta kutusu bulunamadı | `INVALID` (Gönderimden kesinlikle dışla) |
| **`552`** | Posta kutusu dolu (Over Quota) | `RISKY` (Soft bounce riski yüksek) |
| **`450` / `451` / `452`** | Greylisting veya geçici hız sınırı | `UNKNOWN_RETRY` (15 dk sonra tekrar dene) |
| **`421` / Timeout** | Sunucu bağlantıyı kapattı / Port 25 engelli | Özel doğrulama API'sine (ZeroBounce, MillionVerifier, BounceBan) devret |

> **Operasyonel Gerçeklik (Port 25 ve Microsoft 365 / Mimecast):**  
> Bulut sağlayıcıların çoğu (AWS EC2, GCP, Azure) varsayılan olarak giden Port 25 trafiğini engeller; ayrıca Microsoft 365 ve Proofpoint gibi kurumsal ağ geçitleri doğrudan SMTP problarına karşı agresif hız sınırı veya sahte `250 OK` (Catch-All) yanıtı verir. Bu nedenle üretim sistemlerinde **hibrit doğrulama** kullanılır: Katman 1–3 yerel olarak sıfır maliyetle çalıştırılır; Katman 4–5 ise temiz PTR/rDNS kayıtlı adanmış doğrulama IP'lerinden veya Catch-All uzmanlığı olan harici doğrulama API'leri üzerinden yürütülür.

---

## 3. Python ile Çok Katmanlı Doğrulama Boru Hattı

```python
from __future__ import annotations

import asyncio
import re
import smtplib
import socket
import uuid
from enum import Enum
from typing import List, Optional, Set

import dns.asyncresolver
from pydantic import BaseModel

# Katı pratik RFC 5322 alt kümesi
EMAIL_REGEX = re.compile(
    r"^[a-zA-Z0-9.!#$%&'*+/=?^_`{|}~-]+@"
    r"[a-zA-Z0-9](?:[a-zA-Z0-9-]{0,61}[a-zA-Z0-9])?"
    r"(?:\.[a-zA-Z0-9](?:[a-zA-Z0-9-]{0,61}[a-zA-Z0-9])?)+$"
)

# Tek kullanımlık (disposable) örnek alan adları — üretimde 5.000+ satırlık güncel liste yüklenir
DISPOSABLE_DOMAINS: Set[str] = {
    "mailinator.com", "guerrillamail.com", "10minutemail.com",
    "tempmail.com", "yopmail.com", "sharklasers.com", "trashmail.com",
}

# Bireysel karar verici olmayan genel/rol bazlı önekler
ROLE_PREFIXES: Set[str] = {
    "info", "support", "sales", "contact", "admin", "billing",
    "noreply", "no-reply", "hello", "help", "careers", "hr", "abuse", "postmaster",
}


class VerificationStatus(str, Enum):
    VERIFIED = "VERIFIED"
    CATCH_ALL = "CATCH_ALL"
    RISKY_ROLE = "RISKY_ROLE"
    INVALID = "INVALID"
    UNKNOWN = "UNKNOWN"


class EmailVerificationResult(BaseModel):
    email: str
    status: VerificationStatus
    reason: str
    mx_hosts: List[str] = []
    smtp_code: Optional[int] = None


async def resolve_mx_records(domain: str, timeout: float = 4.0) -> List[str]:
    resolver = dns.asyncresolver.Resolver()
    resolver.lifetime = timeout
    try:
        answers = await resolver.resolve(domain, "MX")
        sorted_mx = sorted(answers, key=lambda r: r.preference)
        return [str(r.exchange).rstrip(".") for r in sorted_mx]
    except Exception:
        return []


def _smtp_rcpt_probe_sync(
    mx_host: str,
    target_email: str,
    helo_domain: str,
    mail_from: str,
    timeout: float = 8.0,
) -> tuple[int, str]:
    """
    Senkron SMTP RCPT TO el sıkışması (asyncio.to_thread içinde çalıştırılır).
    DATA komutu asla gönderilmez.
    """
    server = smtplib.SMTP(timeout=timeout)
    try:
        server.connect(mx_host, 25)
        server.ehlo(helo_domain)
        server.mail(mail_from)
        code, msg = server.rcpt(target_email)
        server.rset()
        server.quit()
        return int(code), msg.decode("utf-8", errors="ignore")
    except smtplib.SMTPResponseException as exc:
        return int(exc.smtp_code), str(exc.smtp_error)
    except (socket.timeout, ConnectionRefusedError, OSError) as exc:
        return 0, f"NETWORK_ERROR:{exc}"
    finally:
        try:
            server.close()
        except Exception:
            pass


async def verify_email_pipeline(
    raw_email: str,
    helo_domain: str = "verify.example.com",
    mail_from: str = "probe@verify.example.com",
    enable_smtp_probe: bool = True,
) -> EmailVerificationResult:
    email = raw_email.strip().lower()

    # Katman 1: Sözdizimi Kontrolü
    if not EMAIL_REGEX.match(email) or len(email) > 254:
        return EmailVerificationResult(email=email, status=VerificationStatus.INVALID, reason="SYNTAX_INVALID")

    local_part, domain = email.split("@", 1)

    # Katman 2: Disposable ve Rol Bazlı Filtre
    if domain in DISPOSABLE_DOMAINS:
        return EmailVerificationResult(email=email, status=VerificationStatus.INVALID, reason="DISPOSABLE_DOMAIN")

    if local_part in ROLE_PREFIXES:
        return EmailVerificationResult(email=email, status=VerificationStatus.RISKY_ROLE, reason="ROLE_BASED_ADDRESS")

    # Katman 3: DNS MX Kontrolü
    mx_hosts = await resolve_mx_records(domain)
    if not mx_hosts:
        return EmailVerificationResult(email=email, status=VerificationStatus.INVALID, reason="NO_MX_RECORD")

    if not enable_smtp_probe:
        return EmailVerificationResult(
            email=email, status=VerificationStatus.UNKNOWN, reason="MX_OK_SMTP_SKIPPED", mx_hosts=mx_hosts
        )

    primary_mx = mx_hosts[0]

    # Katman 4: Catch-All (Accept-All) Tespiti
    random_probe = f"nonexistent-{uuid.uuid4().hex[:12]}@{domain}"
    catchall_code, _ = await asyncio.to_thread(
        _smtp_rcpt_probe_sync, primary_mx, random_probe, helo_domain, mail_from
    )
    if catchall_code == 250:
        return EmailVerificationResult(
            email=email,
            status=VerificationStatus.CATCH_ALL,
            reason="DOMAIN_ACCEPTS_ALL_RECIPIENTS",
            mx_hosts=mx_hosts,
            smtp_code=250,
        )

    # Katman 5: Hedef E-posta SMTP RCPT TO Doğrulaması
    code, msg = await asyncio.to_thread(
        _smtp_rcpt_probe_sync, primary_mx, email, helo_domain, mail_from
    )

    if code in (250, 251):
        return EmailVerificationResult(
            email=email, status=VerificationStatus.VERIFIED, reason="SMTP_250_OK", mx_hosts=mx_hosts, smtp_code=code
        )
    if code in (550, 551, 553):
        return EmailVerificationResult(
            email=email, status=VerificationStatus.INVALID, reason=f"SMTP_HARD_REJECT:{msg[:80]}", mx_hosts=mx_hosts, smtp_code=code
        )
    return EmailVerificationResult(
        email=email, status=VerificationStatus.UNKNOWN, reason=f"SMTP_TEMP_OR_BLOCKED:{code}", mx_hosts=mx_hosts, smtp_code=code
    )
```

---

## 4. Geri Dönme Oranını %1 Altında Tutma ve Veri Çürümesi (Data Decay) Yönetimi

Doğrulama tek seferlik bir işlem değil, sürekli bir hijyen döngüsüdür:

1. **Gönderim Öncesi Tazelik Kapısı (Just-in-Time Verification TTL):**  
   Bir kişi 6 ay önce `VERIFIED` işaretlenmiş olsa bile bugün işten ayrılmış olabilir. Gönderim işçisi (`Delivery Worker`), `email_verified_at` değeri **30 günden eskiyse** mesajı göndermeden önce kaydı otomatik olarak yeniden doğrulama kuyruğuna yönlendirmelidir.
2. **Catch-All Karantina Politikası:**  
   Kurumsal şirketlerin yaklaşık %25–35'i Catch-All sunucu kullanır. Bu adresleri tamamen çöpe atmak yerine; ya Catch-All doğrulama uzmanlığı olan harici servislerle (örn. BounceBan/Scrubby) ek katmandan geçirin ya da yalnızca **yüksek ICP + yüksek Intent** hesaplarda ayrı bir izole gönderim havuzundan (bounce oranı < %2 alarmıyla) gönderin.
3. **Otomatik Baskılama (Circuit Breaker on Bounce):**  
   Herhangi bir gönderim alan adında son 24 saatteki Hard Bounce oranı **%1.5'i** aştığında, sistem o kampanyayı otomatik olarak duraklatmalı (`PAUSED_HIGH_BOUNCE`) ve doğrulama katmanında anomali incelemesi başlatmalıdır.
4. **Haftalık Veri Çürümesi (Data Decay) Taraması:**  
   Aktif sekans veya CRM fırsatında olmayan, 90 günden eski tüm `contacts` kayıtları periyodik olarak MX ve iş değişikliği kontrolünden geçirilir; ayrılan karar vericiler yeni şirketlerinde yeni bir **Champion Job Change** sinyali olarak sisteme geri beslenir.

---

## Mühendislik Kontrol Listesi

- [ ] Gönderim kuyruğuna giren her adres 5 katmanlı doğrulamadan (Syntax → Disposable/Role → MX → Catch-All → SMTP/API) geçiyor mu?
- [ ] `email_verified_at` yaşı 30 günü aşan kayıtlar gönderim öncesinde otomatik olarak yeniden doğrulanıyor mu (Just-in-Time TTL)?
- [ ] Catch-All (`CATCH_ALL`) adresleri doğrudan `VERIFIED` havuzuna karıştırılmadan ayrı bir politika ve itibar korumasıyla yönetiliyor mu?
- [ ] Herhangi bir Hard Bounce (`550`) olayı geri besleme döngüsüyle `gtm.contacts.is_suppressed = TRUE` bayrağını anında tetikliyor mu?
- [ ] Gönderim alan adı başına 24 saatlik Hard Bounce oranı `%1.5` eşiğini geçtiğinde kampanyayı otomatik durduran bir devre kesici (circuit breaker) aktif mi?

---

**Önceki Bölüm:** [3.2. Şelale Zenginleştirme (Waterfall Enrichment) Algoritmaları](./02-waterfall-enrichment-algoritmalari.md)  
**Ana Sayfa:** [GTM Engineering Curriculum README](../../README.md)
