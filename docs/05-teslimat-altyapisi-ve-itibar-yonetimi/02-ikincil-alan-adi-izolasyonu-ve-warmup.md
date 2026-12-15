# 5.2. İkincil Alan Adı İzolasyonu ve Algoritmik Warm-Up Mimarisi

> *"Ana kurumsal alan adınızdan (`sirket.com`) soğuk outbound göndermek, üretim veritabanınızla aynı sunucuda yük testi (stress test) çalıştırmaya benzer. Tek bir spam dalgası, mevcut müşterilerinize giden faturaları, şifre sıfırlama bağlantılarını ve sözleşme e-postalarını spam klasörüne gömer."*

---

## 1. Hata İzolasyonu (Blast Radius Isolation)

E-posta servis sağlayıcıları (ESP) itibarı (Sender Reputation) hem **IP adresi** hem de **kök alan adı (Domain)** düzeyinde puanlar. Bir alan adı kara listeye (Spamhaus DBL, Barracuda) girdiğinde veya Gmail/Microsoft nezdinde spam skoru yükseldiğinde, bu alan adından gönderilen *tüm* işlemsel (transactional) ve kurumsal e-postalar zarar görür.

Çözüm, **İkincil Alan Adı İzolasyonu (Secondary Domain Isolation)** mimarisidir:

```text
[ANA ALAN ADI: acme.com]          ──► Yalnızca Kurumsal İletişim, Fatura, Auth/SSO
   (Outbound kesinlikle yasak!)       (Sıfır soğuk e-posta riski)

[İKİNCİL ALAN ADI HAVUZU]         ──► HTTP 301 Redirect ─► https://acme.com
   ├── get-acme.com               ──► 3 Posta Kutusu (Google Workspace)
   ├── try-acme.com               ──► 3 Posta Kutusu (Google Workspace)
   ├── acme-hq.com                ──► 3 Posta Kutusu (Microsoft 365)
   └── acme-labs.com              ──► 3 Posta Kutusu (Microsoft 365)
```

**Temel İzolasyon Kuralları:**
1. **Alt Alan Adı (Subdomain) Değil, Ayrı Kök Alan Adı:** `mail.acme.com` yerine `get-acme.com` kullanılır; çünkü ağır spam cezaları alt alan adından kök alan adına (`acme.com`) taşabilir.
2. **ESP Çeşitlendirmesi (Provider Matching):** Havuzun yarısı Google Workspace, yarısı Microsoft 365 üzerinde konumlandırılır. Alıcının MX kaydına göre Google alıcısına Google posta kutusundan, Microsoft alıcısına Microsoft posta kutusundan gönderim yapılır (ESP Matching).
3. **301 Yönlendirmesi:** Bir alıcı merak edip `get-acme.com` adresini tarayıcıya yazdığında 404 görmek yerine ana siteye (`https://acme.com`) yönlendirilmelidir.

---

## 2. Posta Kutusu Havuzu Boyutlandırma Matematiği (Mailbox Pool Sizing)

Geleneksel "tek posta kutusundan günde 500 e-posta at" yaklaşımı modern hız sınırlayıcıları (rate limiters) anında tetikler. Güvenli yatay ölçekleme (horizontal scaling) formülü şudur:

$$N_{\text{mailbox}} = \left\lceil \frac{V_{\text{daily}}}{C_{\text{cold}} \cdot (1 - \alpha_{\text{buffer}})} \right\rceil, \qquad N_{\text{domain}} = \left\lceil \frac{N_{\text{mailbox}}}{M_{\text{per\_domain}}} \right\rceil$$

Burada:
* $V_{\text{daily}}$: Hedeflenen günlük soğuk e-posta hacmi.
* $C_{\text{cold}}$: Posta kutusu başına güvenli günlük soğuk gönderim limiti (**25–30 e-posta/gün**, ısındırma trafiği hariç).
* $M_{\text{per\_domain}}$: Alan adı başına maksimum posta kutusu sayısı (**2–3 adet**; toplam alan adı hacmi $\le 90$ soğuk e-posta/gün).
* $\alpha_{\text{buffer}}$: Karantina ve rotasyon yedeği (**%25**, yani `0.25`).

### Örnek Kapasite Planlama Tablosu

| Günlük Hedef Hacim ($V_{\text{daily}}$) | Aktif Posta Kutusu ($C_{\text{cold}}=30$) | %25 Yedek Dahil Toplam Kutu | Gerekli İkincil Alan Adı ($M=3$) | Aylık Tahmini Altyapı Maliyeti |
| :---: | :---: | :---: | :---: | :---: |
| **300 / gün** (~6.000/ay) | 10 | 14 | 5 | ~\$105 / ay |
| **1.000 / gün** (~20.000/ay) | 34 | 45 | 15 | ~\$330 / ay |
| **3.000 / gün** (~60.000/ay) | 100 | 134 | 45 | ~\$990 / ay |

---

## 3. Algoritmik Isındırma (Warm-Up) Rampası

Yeni tescil edilmiş bir alan adı (domain age < 14 gün) sıfır itibara sahiptir. İlk günden 30 soğuk e-posta atmak, yeni alan adını anında spam kara deliğine (sandbox) sokar.

**21–28 Günlük Kademeli Isındırma Protokolü:**

| Dönem | Günlük Warm-Up Etkileşimi | Günlük Soğuk Gönderim | Hedef Yanıt Oranı (Warm-Up Ağı) |
| :--- | :---: | :---: | :---: |
| **1–7. Gün** | 5 → 15 (+2/gün) | **0** | %35–45 |
| **8–14. Gün** | 15 → 30 (+2/gün) | **0** | %30–40 |
| **15–21. Gün** | 30 (Sabit) | **5 → 15** (+2/gün) | %25–30 |
| **22–28. Gün** | 20 (Bakım modu) | **15 → 30** (+2/gün) | %25 |
| **29. Gün+** | 15–20 (Sürekli bakım) | **25–30** (Üretim tavanı) | %25 |

**Gönderim Pacing (Zamanlama Dağıtımı):**
30 e-postayı sabah 09:00'da 10 saniyede göndermek bot sinyali üretir. Her posta kutusu, alıcının yerel mesai saatleri içinde (08:30–17:00) **Poisson dağılımlı rastgele aralıklarla** (ortalama 10–18 dakika ara ile) gönderim yapmalıdır.

---

## 4. Sağlık Eşikleri ve Otomatik Karantina (Domain Quarantine)

Google Postmaster Tools, Microsoft SNDS ve kendi SMTP telemetrimizden gelen sinyaller gerçek zamanlı izlenir. Aşağıdaki eşikler aşıldığında **insan müdahalesi beklenmeden** ilgili posta kutusu veya alan adı otomatik olarak karantinaya alınır:

| Telemetri Metriği | Sağlıklı (Yeşil) | Uyarı (Sarı — Hacmi %50 Düşür) | Kritik (Kırmızı — Otomatik Karantina) |
| :--- | :---: | :---: | :---: |
| **Spam Şikayet Oranı (Complaint Rate)** | $< \%0.10$ | $\%0.10 - \%0.25$ | **$\ge \%0.30$** (Google/Yahoo üst sınırı) |
| **Hard Bounce Oranı** | $< \%1.0$ | $\%1.0 - \%2.0$ | **$\ge \%2.5$** |
| **Soft Bounce / 4xx Deferral Oranı** | $< \%3.0$ | $\%3.0 - \%6.0$ | **$\ge \%8.0$** (Rate limit / throttling) |
| **Birincil Gelen Kutusu (Seed Inbox Placement)** | $\ge \%90$ | $\%78 - \%89$ | **$< \%75$** |
| **DNSBL Kara Liste (Spamhaus, SORBS vb.)** | 0 liste | 1 ikincil liste | **Herhangi bir ana liste (Tier-1)** |

---

## 5. Alan Adı Rotasyonu ve Karantina Otomasyonu (Python)

Aşağıdaki üretim bileşeni, posta kutusu havuzunun sağlık durumunu her saat değerlendirir; eşiği aşan kutuları karantinaya alıp yedek havuzdan (warm standby) sağlıklı kutuyu devreye sokar:

```python
from __future__ import annotations
from dataclasses import dataclass
from enum import Enum

class MailboxState(str, Enum):
    WARMING = "warming"
    ACTIVE = "active"
    THROTTLED = "throttled"
    QUARANTINED = "quarantined"

@dataclass
class MailboxTelemetry:
    mailbox_id: str
    domain: str
    provider: str               # "google" | "microsoft"
    state: MailboxState
    daily_limit: int
    sent_7d: int
    hard_bounces_7d: int
    spam_complaints_7d: int
    seed_inbox_rate: float      # 0.0 - 1.0

    @property
    def bounce_rate(self) -> float:
        return self.hard_bounces_7d / max(self.sent_7d, 1)

    @property
    def complaint_rate(self) -> float:
        return self.spam_complaints_7d / max(self.sent_7d, 1)

def evaluate_mailbox_health(mb: MailboxTelemetry) -> tuple[MailboxState, int, str]:
    """
    Telemetriye göre yeni durumu ve günlük soğuk gönderim limitini belirler.
    """
    if mb.sent_7d < 30:
        return mb.state, mb.daily_limit, "INSUFFICIENT_SAMPLE"

    # KIRMIZI EŞİK: Derhal karantinaya al
    if (
        mb.complaint_rate >= 0.003
        or mb.bounce_rate >= 0.025
        or mb.seed_inbox_rate < 0.75
    ):
        return (
            MailboxState.QUARANTINED,
            0,
            f"QUARANTINE: complaint={mb.complaint_rate:.3%}, "
            f"bounce={mb.bounce_rate:.2%}, inbox={mb.seed_inbox_rate:.1%}",
        )

    # SARI EŞİK: Hızı %50 düşür
    if (
        mb.complaint_rate >= 0.001
        or mb.bounce_rate >= 0.015
        or mb.seed_inbox_rate < 0.88
    ):
        reduced_limit = max(10, mb.daily_limit // 2)
        return MailboxState.THROTTLED, reduced_limit, "THROTTLED_50_PCT"

    # YEŞİL EŞİK: Normal üretim
    return MailboxState.ACTIVE, 30, "HEALTHY"
```

---

## 6. Mühendislik Kontrol Listesi

- [ ] **Ana Alan Adı Koruması:** Ana kurumsal alan adından (`sirket.com`) hiçbir soğuk outbound kampanyası gönderilmiyor.
- [ ] **HTTP 301 Yönlendirmesi:** Tüm ikincil alan adları SSL sertifikalı şekilde ana web sitesine 301 yönlendirmesi yapıyor.
- [ ] **ESP Çeşitlendirmesi ve Eşleme:** Havuz hem Google Workspace hem Microsoft 365 posta kutularını barındırıyor; alıcı MX kaydına göre sağlayıcı eşlemesi aktif.
- [ ] **%25 Yedek Kapasite (Warm Standby):** Havuzdaki kutuların en az %25'i sürekli ısındırılmış yedek olarak bekletiliyor; karantina anında hacim düşüşü yaşanmıyor.
- [ ] **Spam ve Bounce Devre Kesicileri:** Şikayet oranı $\ge \%0.3$ veya hard bounce $\ge \%2.5$ olduğunda gönderim otonom olarak durduruluyor.
- [ ] **Tek Tıkla Abonelikten Çıkma / Opt-Out:** Her mesajda sade ve hızlı bir çıkış mekanizması sunuluyor; çıkış talepleri spam şikayetine dönüşmeden saniyeler içinde global suppression listesine yazılıyor.
