# 1.1. İdeal Müşteri Profili (ICP) ve TAM'ın Matematiksel Modellemesi

> *"Ölçemediğiniz şeyi yönetemezsiniz; modelleyemediğiniz şeyi otomatikleştiremezsiniz."*  
> — **Peter Drucker** (Sistem Mühendisliği Yorumu)

Geleneksel B2B organizasyonlarında İdeal Müşteri Profili (Ideal Customer Profile — **ICP**), genellikle bir slayt destesinde yer alan muğlak ve sözel tanımlardan ibarettir: *"50 ile 500 çalışanı olan, hızlı büyüyen SaaS şirketleri."* Bu tür nitel tanımlamalar insan sezgisini yönlendirmek için yeterli gibi görünse de, **otonom veri boru hatları (data pipelines)** ve programatik hedefleme sistemleri için tamamen işlevsizdir. Bir makine "hızlı büyüyen" kavramını yorumlayamaz; ancak belirli bir öznitelik vektörünün hedef uzaydaki konumunu, ağırlıklı iç çarpımını veya kosinüs benzerliğini deterministik olarak hesaplayabilir.

Bu bölümde ICP ve Toplam Adreslenebilir Pazar (**TAM — Total Addressable Market**) kavramlarını pazarlama jargonundan çıkarıp; **çok boyutlu öznitelik vektörleri (multi-dimensional feature vectors)**, **ağırlıklı skorlama fonksiyonları** ve **uzaklık/benzerlik metrikleri** üzerine kurulu matematiksel bir modele dönüştüreceğiz.

---

## 1. ICP'nin Vektör Uzayında Tanımlanması

Bir B2B kurumu (Account), yalnızca adı ve alan adı olan bir satır değildir; $d$ boyutlu bir öznitelik uzayında ($\mathbb{R}^d$) konumlanan bir vektördür:

$$\mathbf{x}_i = \begin{bmatrix} x_{i,1} & x_{i,2} & \dots & x_{i,d} \end{bmatrix}^T \in \mathbb{R}^d$$

Bu öznitelikler dört temel ortogonal eksene ayrılır:

| Eksen | Örnek Öznitelikler | Veri Tipi / Normalizasyon | Sinyal Gücü |
| :--- | :--- | :--- | :--- |
| **Firmografik (Firmographic)** | Çalışan sayısı, yıllık tahmini gelir (ARR), sektör (NAICS/SIC), merkez lokasyon, yatırım aşaması | Log-normalizasyon (`log1p`), One-Hot / Target Encoding | Orta (Statik taban) |
| **Teknografik (Technographic)** | Bulut sağlayıcısı (AWS/GCP), CRM (Salesforce/HubSpot), veri ambarı (Snowflake/BigQuery), kimlik sağlayıcı (Okta) | İkili (Binary) veya TF-IDF ağırlıklı teknoloji vektörü | Yüksek (Uyumluluk ve olgunluk) |
| **Büyüme ve Operasyonel (Velocity)** | Son 6 aydaki mühendislik ekibi büyüme oranı, açık teknik pozisyon oranı, son yatırım üzerinden geçen ay | Min-Max ölçekleme $[0, 1]$ veya Z-Score | Çok Yüksek (Bütçe ve aciliyet) |
| **Yapısal / Düzenleyici (Structural)** | SOC2/ISO27001 gereksinimi, çoklu bölge (multi-region) varlığı, PLG/Self-serve fiyatlandırma sayfası | İkili bayrak (Boolean) veya kategorik skor | Yüksek (Satın alma eşiği) |

### 1.1. Sert Kısıtlar (Hard Filters) vs. Yumuşak Skorlama (Soft Scoring)

ICP modellemesinde en sık yapılan mimari hatalardan biri, **diskalifiye edici kuralları** puanlama formülünün içine gömmektir. Örneğin, ürününüz yalnızca AWS üzerinde çalışıyorsa, AWS kullanmayan bir şirketin çalışan sayısı ve büyüme hızı ne kadar mükemmel olursa olsun toplam skorunun sıfır olması gerekir.

Bunun için iki aşamalı bir değerlendirme fonksiyonu tanımlanır:

1. **Uygunluk Kapısı (Eligibility Gate — $G(\mathbf{x}_i) \in \{0, 1\}$):** Deterministik boolean kısıtlar (örn. desteklenen coğrafya, minimum çalışan eşiği, zorunlu teknoloji bağımlılığı, yasaklı sektör/rakip filtresi).
2. **Sürekli Uyum Skoru (Continuous Fit Score — $F(\mathbf{x}_i) \in [0, 100]$):** Kapıdan geçen her hesap için sürekli uzayda hesaplanan nicel uygunluk skoru.

```text
                        ┌─────────────────────────────┐
   Ham Hesap Kaydı ───► │  1. Uygunluk Kapısı G(x)    │ ──(G = 0)──► Diskalifiye (TAM Dışı)
                        │  (Sert Kısıtlar / Boolean)  │
                        └──────────────┬──────────────┘
                                    (G = 1)
                                       ▼
                        ┌─────────────────────────────┐
                        │  2. Öznitelik Normalizasyon │
                        │  (Log, Min-Max, Tech-Vec)   │
                        └──────────────┬──────────────┘
                                       ▼
                        ┌─────────────────────────────┐
                        │  3. Hibrit Skorlama Motoru  │
                        │  α·Weighted + (1-α)·Cosine  │
                        └──────────────┬──────────────┘
                                       ▼
               ┌───────────────────────┼───────────────────────┐
               ▼                       ▼                       ▼
        Tier 1 (80-100)         Tier 2 (60-79)          Tier 3 (< 60)
     Otonom Derin Araştırma   Yarı-Otonom Sekans      Pasif İzleme (CDC)
```

---

## 2. Matematiksel Skorlama Formülleri

### 2.1. Ağırlıklı Doğrusal Skorlama (Weighted Linear Model)

Her normalize edilmiş öznitelik $z_{i,j} \in [0, 1]$ için bir alan uzmanlığı veya tarihsel dönüşüm verisinden öğrenilmiş ağırlık $w_j \ge 0$ ($\sum_{j=1}^{d} w_j = 1$) tanımlanır:

$$S_{\text{linear}}(\mathbf{x}_i) = G(\mathbf{x}_i) \cdot 100 \cdot \sum_{j=1}^{d} w_j \, z_{i,j}$$

**Doğrusal Olmayan Dönüşüm (Ölçekleme) Zorunluluğu:**  
Çalışan sayısı veya gelir gibi öznitelikler ağır kuyruklu (heavy-tailed / Pareto) dağılıma sahiptir. 50 çalışanlı bir şirket ile 500 çalışanlı bir şirket arasındaki operasyonel fark, 50.000 ile 50.450 arasındaki farkla aynı değildir. Ayrıca ICP'nin ideal bir "altın aralığı" (sweet spot) vardır (örneğin 100–800 çalışan). Bu durumda **Gauss (Çan Eğrisi) Uygunluk Fonksiyonu** kullanılır:

$$z_{\text{emp}}(n) = \exp\left(-\frac{(\ln(n) - \ln(\mu_{\text{ideal}}))^2}{2 \sigma^2}\right)$$

Burada $\mu_{\text{ideal}}$ ideal çalışan sayısı (örn. 250), $\sigma$ ise log-uzaydaki tolerans genişliğidir. Bu fonksiyon $n = 250$ noktasında $1.0$ değerini alır; şirket çok küçük ($n=10$) veya aşırı büyük ($n=20.000$) olduğunda pürüzsüz biçimde $0$'a yaklaşır.

### 2.2. Kosinüs Benzerliği ile "Centroid" Tabanlı ICP Modellemesi

Eğer CRM'inizde en az 30–50 adet yüksek net gelir tutma (NRR > %110) ve düşük satış döngüsüne sahip **Kazanılmış (Closed-Won)** müşteri varsa, ağırlıkları elle tahmin etmek yerine bu müşterilerin normalize edilmiş öznitelik vektörlerinin **ağırlık merkezini (ICP Centroid — $\boldsymbol{\mu}_{\text{ICP}}$)** hesaplayabilirsiniz:

$$\boldsymbol{\mu}_{\text{ICP}} = \frac{\sum_{k \in \mathcal{W}} \text{ACV}_k \cdot \mathbf{z}_k}{\sum_{k \in \mathcal{W}} \text{ACV}_k}$$

Yeni bir aday şirketin ($\mathbf{z}_i$) bu ideal merkeze olan yönetsel ve teknografik benzerliği **Ağırlıklı Kosinüs Benzerliği (Weighted Cosine Similarity)** ile ölçülür:

$$\text{Sim}_{\cos}(\mathbf{z}_i, \boldsymbol{\mu}_{\text{ICP}}) = \frac{\sum_{j=1}^{d} w_j \, z_{i,j} \, \mu_{\text{ICP}, j}}{\sqrt{\sum_{j=1}^{d} w_j \, z_{i,j}^2} \cdot \sqrt{\sum_{j=1}^{d} w_j \, \mu_{\text{ICP}, j}^2}}$$

### 2.3. Bileşik (Hibrit) ICP Skoru ve TAM Katmanlandırması

Üretim sistemlerinde en dayanıklı yaklaşım, kural tabanlı ağırlıklı skor ile tarihsel centroid benzerliğini harmanlamaktır:

$$\text{ICP\_Score}(\mathbf{x}_i) = G(\mathbf{x}_i) \cdot \left[ \alpha \cdot S_{\text{linear}}(\mathbf{x}_i) + (1 - \alpha) \cdot \left(100 \cdot \text{Sim}_{\cos}(\mathbf{z}_i, \boldsymbol{\mu}_{\text{ICP}})\right) \right]$$

* Soğuk başlangıç (Cold Start) aşamasında (az sayıda kazanılmış müşteri): $\alpha = 0.85$.
* Olgun veri aşamasında (> 100 kazanılmış müşteri): $\alpha = 0.40$ (veri güdümlü centroid ağırlığı artar).

### 2.4. TAM, SAM ve SOM'un Veritabanı Seviyesinde Hesaplanması

Geleneksel "yukarıdan aşağıya" (Top-Down: *"Küresel SaaS pazarı 200 milyar dolar, %1'ini alsak..."*) TAM hesaplaması mühendislik açısından geçersizdir. GTM Mühendisliğinde TAM, **aşağıdan yukarıya (Bottom-Up)** olarak her bir hesabın beklenen yıllık sözleşme değeri ($\widehat{\text{ACV}}_i$) ve dönüşüm olasılığı ($P(\text{win} \mid \mathbf{x}_i)$) üzerinden hesaplanır:

$$\text{TAM}_{\text{bottom-up}} = \sum_{i \in \mathcal{U}} G(\mathbf{x}_i) \cdot \widehat{\text{ACV}}_i$$

$$\text{Ağırlıklı Boru Hattı Potansiyeli (Expected Value)} = \sum_{i \in \mathcal{U}} G(\mathbf{x}_i) \cdot \widehat{\text{ACV}}_i \cdot P(\text{win} \mid \text{ICP\_Score}(\mathbf{x}_i))$$

---

## 3. Üretim Seviyesi Uygulama (Python + SQL)

### 3.1. Python ile Hibrit ICP Skorlama ve Kosinüs Benzerliği Motoru

Aşağıdaki modül, `Pydantic` ile katı veri doğrulaması yapar, log-Gauss ölçekleme uygular ve hem firmografik hem de teknografik vektörler üzerinden hibrit ICP skoru üretir.

```python
from __future__ import annotations

import math
from enum import Enum
from typing import Dict, List, Set

import numpy as np
from pydantic import BaseModel, Field


class AccountTier(str, Enum):
    TIER_1 = "TIER_1"        # 80 - 100: Tam otonom derin araştırma + çok kanallı sekans
    TIER_2 = "TIER_2"        # 60 - 79:  Sinyal bazlı tetikleme
    TIER_3 = "TIER_3"        # 40 - 59:  Pasif CDC izleme
    DISQUALIFIED = "DISQUALIFIED"


class AccountFeatures(BaseModel):
    domain: str
    country_code: str
    industry_code: str
    employee_count: int = Field(..., ge=1)
    eng_headcount_growth_6m: float = Field(..., ge=-1.0, le=5.0)  # örn. 0.25 = %25 büyüme
    estimated_arr_usd: float = Field(..., ge=0.0)
    tech_stack: Set[str] = Field(default_factory=set)
    has_soc2_or_iso: bool = False
    is_competitor: bool = False


class ICPModelConfig(BaseModel):
    allowed_countries: Set[str] = {"US", "CA", "GB", "DE", "NL", "FR", "TR"}
    excluded_industries: Set[str] = {"GOVERNMENT", "GAMBLING", "ADULT"}
    min_employees: int = 20
    max_employees: int = 5000
    ideal_employees: int = 250
    employee_log_sigma: float = 1.15
    target_tech_weights: Dict[str, float] = {
        "snowflake": 0.25,
        "bigquery": 0.20,
        "salesforce": 0.20,
        "hubspot": 0.15,
        "dbt": 0.10,
        "aws": 0.10,
    }
    feature_weights: Dict[str, float] = {
        "emp_fit": 0.25,
        "growth_fit": 0.25,
        "arr_fit": 0.15,
        "tech_fit": 0.25,
        "compliance_fit": 0.10,
    }
    alpha_linear: float = 0.60  # %60 doğrusal skor, %40 centroid kosinüs benzerliği


class ICPScoreResult(BaseModel):
    domain: str
    eligible: bool
    disqualification_reason: str | None = None
    linear_score: float = 0.0
    cosine_similarity: float = 0.0
    final_score: float = 0.0
    tier: AccountTier = AccountTier.DISQUALIFIED
    feature_vector: Dict[str, float] = Field(default_factory=dict)


class ICPScoringEngine:
    def __init__(self, config: ICPModelConfig, icp_centroid: np.ndarray | None = None):
        self.cfg = config
        # Tarihsel Closed-Won müşteri ağırlık merkezi (feature_weights sırasıyla)
        self.centroid = (
            icp_centroid
            if icp_centroid is not None
            else np.array([0.92, 0.80, 0.85, 0.88, 0.90], dtype=np.float64)
        )
        self.weight_vec = np.array(
            [
                self.cfg.feature_weights["emp_fit"],
                self.cfg.feature_weights["growth_fit"],
                self.cfg.feature_weights["arr_fit"],
                self.cfg.feature_weights["tech_fit"],
                self.cfg.feature_weights["compliance_fit"],
            ],
            dtype=np.float64,
        )

    def _check_eligibility(self, acc: AccountFeatures) -> tuple[bool, str | None]:
        if acc.is_competitor:
            return False, "COMPETITOR_DOMAIN"
        if acc.country_code.upper() not in self.cfg.allowed_countries:
            return False, f"UNSUPPORTED_GEO:{acc.country_code}"
        if acc.industry_code.upper() in self.cfg.excluded_industries:
            return False, f"EXCLUDED_INDUSTRY:{acc.industry_code}"
        if not (self.cfg.min_employees <= acc.employee_count <= self.cfg.max_employees):
            return False, f"HEADCOUNT_OUT_OF_BOUNDS:{acc.employee_count}"
        return True, None

    def _log_gaussian(self, value: float, ideal: float, sigma: float) -> float:
        diff = math.log(max(value, 1.0)) - math.log(ideal)
        return math.exp(-(diff ** 2) / (2.0 * (sigma ** 2)))

    def _vectorize(self, acc: AccountFeatures) -> Dict[str, float]:
        emp_fit = self._log_gaussian(
            acc.employee_count, self.cfg.ideal_employees, self.cfg.employee_log_sigma
        )
        # Büyüme oranı: %0 -> 0.2, %30+ -> 1.0 (sigmoid benzeri kırpılmış ölçek)
        growth_fit = max(0.0, min(1.0, (acc.eng_headcount_growth_6m + 0.05) / 0.35))
        # ARR: 5M - 100M USD arası ideal log-Gauss
        arr_fit = self._log_gaussian(max(acc.estimated_arr_usd, 100_000), 20_000_000, 1.5)

        normalized_stack = {t.lower().strip() for t in acc.tech_stack}
        tech_raw = sum(
            w for tech, w in self.cfg.target_tech_weights.items() if tech in normalized_stack
        )
        tech_fit = min(1.0, tech_raw / 0.65)  # %65 ağırlık kapsaması tam puan verir
        compliance_fit = 1.0 if acc.has_soc2_or_iso else 0.3

        return {
            "emp_fit": round(emp_fit, 4),
            "growth_fit": round(growth_fit, 4),
            "arr_fit": round(arr_fit, 4),
            "tech_fit": round(tech_fit, 4),
            "compliance_fit": round(compliance_fit, 4),
        }

    def _weighted_cosine(self, v1: np.ndarray, v2: np.ndarray) -> float:
        num = float(np.sum(self.weight_vec * v1 * v2))
        denom = float(
            np.sqrt(np.sum(self.weight_vec * (v1 ** 2)))
            * np.sqrt(np.sum(self.weight_vec * (v2 ** 2)))
        )
        return num / denom if denom > 0 else 0.0

    def score(self, acc: AccountFeatures) -> ICPScoreResult:
        eligible, reason = self._check_eligibility(acc)
        if not eligible:
            return ICPScoreResult(
                domain=acc.domain,
                eligible=False,
                disqualification_reason=reason,
                tier=AccountTier.DISQUALIFIED,
            )

        vec_dict = self._vectorize(acc)
        vec = np.array(list(vec_dict.values()), dtype=np.float64)

        linear_score = float(np.dot(self.weight_vec, vec) * 100.0)
        cos_sim = self._weighted_cosine(vec, self.centroid)
        final_score = self.cfg.alpha_linear * linear_score + (1.0 - self.cfg.alpha_linear) * (
            cos_sim * 100.0
        )

        if final_score >= 80.0:
            tier = AccountTier.TIER_1
        elif final_score >= 60.0:
            tier = AccountTier.TIER_2
        elif final_score >= 40.0:
            tier = AccountTier.TIER_3
        else:
            tier = AccountTier.DISQUALIFIED

        return ICPScoreResult(
            domain=acc.domain,
            eligible=True,
            linear_score=round(linear_score, 2),
            cosine_similarity=round(cos_sim, 4),
            final_score=round(final_score, 2),
            tier=tier,
            feature_vector=vec_dict,
        )
```

### 3.2. SQL ile Veri Ambarında (PostgreSQL) TAM Segmentasyonu ve Skorlama

Veri ambarındaki yüz binlerce hesabı toplu (batch) olarak katmanlandırmak ve TAM potansiyelini hesaplamak için aynı matematiksel mantık doğrudan SQL içine gömülebilir:

```sql
WITH normalized_accounts AS (
    SELECT
        a.account_id,
        a.canonical_domain,
        a.employee_count,
        a.estimated_arr_usd,
        -- Log-Gauss çalışan sayısı uygunluğu (ideal = 250, sigma = 1.15)
        EXP(-POWER(LN(GREATEST(a.employee_count, 1)) - LN(250.0), 2) / (2 * POWER(1.15, 2))) AS emp_fit,
        -- Mühendislik ekibi 6 aylık büyüme normalizasyonu
        LEAST(1.0, GREATEST(0.0, (COALESCE(a.eng_growth_6m, 0) + 0.05) / 0.35)) AS growth_fit,
        -- Teknografik eşleşme skoru (JSONB tech_stack dizisi üzerinden)
        LEAST(1.0, (
            (CASE WHEN a.tech_stack ? 'snowflake'  THEN 0.25 ELSE 0 END) +
            (CASE WHEN a.tech_stack ? 'bigquery'   THEN 0.20 ELSE 0 END) +
            (CASE WHEN a.tech_stack ? 'salesforce' THEN 0.20 ELSE 0 END) +
            (CASE WHEN a.tech_stack ? 'hubspot'    THEN 0.15 ELSE 0 END) +
            (CASE WHEN a.tech_stack ? 'dbt'        THEN 0.10 ELSE 0 END) +
            (CASE WHEN a.tech_stack ? 'aws'        THEN 0.10 ELSE 0 END)
        ) / 0.65) AS tech_fit,
        CASE WHEN a.has_soc2_or_iso THEN 1.0 ELSE 0.3 END AS compliance_fit
    FROM gtm.accounts a
    WHERE a.is_current = TRUE
      AND a.is_competitor = FALSE
      AND a.country_code IN ('US', 'CA', 'GB', 'DE', 'NL', 'FR', 'TR')
      AND a.employee_count BETWEEN 20 AND 5000
),
scored AS (
    SELECT
        account_id,
        canonical_domain,
        estimated_arr_usd,
        ROUND(
            (0.30 * emp_fit + 0.30 * growth_fit + 0.30 * tech_fit + 0.10 * compliance_fit) * 100,
            2
        ) AS icp_score
    FROM normalized_accounts
)
SELECT
    CASE
        WHEN icp_score >= 80 THEN 'TIER_1'
        WHEN icp_score >= 60 THEN 'TIER_2'
        WHEN icp_score >= 40 THEN 'TIER_3'
        ELSE 'DISQUALIFIED'
    END AS icp_tier,
    COUNT(*) AS account_count,
    ROUND(AVG(icp_score), 2) AS avg_score,
    -- Beklenen ACV (örnek: şirket tahmini ARR'sinin %0.4'ü, alt/üst limitli)
    SUM(LEAST(150000, GREATEST(12000, estimated_arr_usd * 0.004))) AS bottom_up_tam_usd
FROM scored
GROUP BY 1
ORDER BY 1;
```

---

## 4. Yaygın Mimari Anti-Pattern'ler (Kaçınılması Gereken Hatalar)

1. **Eksik Veriyi Sıfır (`0`) Olarak Kodlamak (Missingness-as-Zero Bias):** Bir şirketin `estimated_arr_usd` değeri veri sağlayıcıdan `NULL` döndüyse, bunu `0` olarak işlemek o şirketi haksız yere diskalifiye eder. Eksik değerler için **emputasyon (imputation)** (örneğin çalışan sayısı × sektör medyanı) yapılmalı ve ayrıca bir `data_completeness_score` tutulmalıdır.
2. **Statik Ağırlıkların Çürümesi (Model Drift):** İlk çeyrekte belirlenen ICP ağırlıkları, ürün yeni özellikler kazandıkça veya pazar doygunluğa ulaştıkça geçerliliğini yitirir. Ağırlıklar her çeyrek CRM `Closed-Won` / `Closed-Lost` verisiyle (bkz. Modül 6.2) yeniden kalibre edilmelidir.
3. **ICP Fit ile Buying Intent'i Tek Skorda Eritmek:** Yüksek ICP uyumu (doğru şirket) ile yüksek satın alma niyeti (doğru zaman) iki ortogonal eksendir. 95 ICP skorlu ancak sıfır sinyalli bir hesapla, 70 ICP skorlu ama dün rakibinizle sözleşme yenileme tarihine 60 gün kalmış bir hesap aynı kuyruğa atılmamalıdır. İki boyutlu bir matris (`Fit × Intent`) kullanılmalıdır.
4. **Sadece "Kazanılanlara" Bakmak (Survivorship Bias):** Sadece CRM'de kazanılan müşterilerden centroid çıkarırken, yüksek churn (kayıp) yaşamış veya destek maliyeti kâr marjını yutmuş müşterileri dışarıda bırakmazsanız, modeliniz "kötü müşterileri" ölçekleyerek getirir. Centroid yalnızca **sağlıklı ve yüksek LTV'li** müşterilerden oluşturulmalıdır.

---

## Mühendislik Kontrol Listesi

- [ ] Sert kısıtlar (Eligibility Gate) ile sürekli puanlama (Soft Scoring) birbirinden kesin olarak ayrıldı mı?
- [ ] Çalışan sayısı ve gelir gibi ağır kuyruklu (heavy-tailed) değişkenler için doğrusal değil, logaritmik veya Gauss ölçekleme kullanıldı mı?
- [ ] `NULL` / eksik zenginleştirme alanları sıfır yerine medyan emputasyon ve veri tamlık bayrağı (`data_completeness`) ile yönetiliyor mu?
- [ ] ICP skoru ile Sinyal/Niyet (Intent) skoru birbirinden bağımsız iki sütun olarak saklanıyor mu?
- [ ] Bottom-up TAM sorgusu, her yeni zenginleştirme veya veri yenileme döngüsünde otomatik olarak yeniden hesaplanabiliyor mu?
- [ ] Model konfigürasyonu (ağırlıklar, ideal merkezler, eşik değerler) kod içine gömülmek yerine versiyonlanmış bir JSON/YAML veya konfigürasyon tablosunda tutuluyor mu?

---

**Sonraki Bölüm:** [1.2. Olay Güdümlü Gelir Döngüleri (Funnel'dan Flywheel'e Geçiş)](./02-olay-gudumlu-gelir-donguleri.md)
