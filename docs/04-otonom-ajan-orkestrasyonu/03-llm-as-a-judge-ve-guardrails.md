# 4.3. Yargıç Olarak LLM (LLM-as-a-Judge) ve Koruma Bariyerleri

> *"Olasılıksal bir modeli dış dünyaya (müşterilerin gelen kutusuna veya CRM'e) doğrudan bağlamak, birim testi yazmadan üretim veritabanına `DROP TABLE` yetkisi vermeye benzer. Otonom sistemlerin güvenilirliği, üretici modelin zekâsından değil, etrafındaki koruma bariyerlerinin (guardrails) katılığından gelir."*

---

## 1. İki Katmanlı Savunma Mimarisi (Defense in Depth)

Büyük Dil Modelleri doğaları gereği olasılıksaldır (probabilistic). En iyi prompt bile %1–3 oranında olgusal kayma, aşırı satışçı ton, yanlış alıcı adı veya spam tetikleyici ifade üretebilir. Ayda 20.000 mesaj üreten bir GTM motorunda %2 hata oranı, **400 adet itibar zedeleyici mesaj** demektir.

Bu riski sıfıra yaklaştırmak için tüm ajan çıktıları dış dünyaya açılmadan önce iki ardışık kapıdan geçer:

```text
                  [Üretici Ajan: SynthesizedMessage]
                                  │
                                  ▼
             ┌─────────────────────────────────────────┐
             │  KATMAN 1: DETERMİNİSTİK BARİYERLER     │
             │  (Sıfır Maliyet, < 5ms Gecikme)         │
             │  • Pydantic şema & karakter/kelime sın. │
             │  • Regex PII / placeholder sızıntı ({{) │
             │  • Spam kelime & link/HTML yasağı       │
             │  • URL & alıntı kaynak doğrulaması      │
             └────────────────────┬────────────────────┘
                                  │ (Geçti)
                                  ▼
             ┌─────────────────────────────────────────┐
             │  KATMAN 2: LLM-AS-A-JUDGE (Yargıç)      │
             │  (Bağımsız Model / Ayrı Prompt)         │
             │  • Olgusal Doğruluk (Grounding: 1-5)    │
             │  • Sinyal-Değer Alakası (Relevance: 1-5)│
             │  • Kurumsal Ton & Doğallık (Tone: 1-5)  │
             │  • Spam/Satış Baskısı Riski (Risk: 1-5) │
             └───────────┬────────────────┬────────────┘
                         │                │
            (Skor >= Eşik)                (Skor < Eşik)
                         │                │
                         ▼                ▼
             [Gönderim Kuyruğu]   [Retry Sayacı < 2?]
                                     ├── Evet ─► Üreticiye Geri Bildirimle Yeniden Üret
                                     └── Hayır ─► [HITL: İnsan Onay Kuyruğu / Red]
```

---

## 2. Katman 1: Deterministik Koruma Bariyerleri

LLM çağırmadan önce yakalanabilecek her hata, geleneksel kod ile milisaniyeler içinde ve sıfır token maliyetiyle elenmelidir:

```python
from __future__ import annotations
import re
from dataclasses import dataclass

SPAM_TRIGGERS = {
    "free", "guarantee", "guaranteed", "act now", "limited time",
    "100% free", "risk-free", "click here", "buy now", "urgent",
    "ücretsiz deneme", "kaçırmayın", "hemen tıklayın", "%100 garanti",
}

UNRESOLVED_TEMPLATE_RE = re.compile(r"(\{\{.*?\}\}|\[[A-Z_]{3,}\]|<INSERT.*?>)")
URL_RE = re.compile(r"https?://\S+")

@dataclass(frozen=True)
class DeterministicCheckResult:
    passed: bool
    violations: list[str]

def run_deterministic_guardrails(
    subject: str,
    body: str,
    recipient_first_name: str,
    company_name: str,
    allowed_max_words: int = 125,
) -> DeterministicCheckResult:
    violations: list[str] = []

    # 1. Çözülmemiş şablon değişkeni sızıntısı
    if UNRESOLVED_TEMPLATE_RE.search(subject) or UNRESOLVED_TEMPLATE_RE.search(body):
        violations.append("UNRESOLVED_PLACEHOLDER_LEAK")

    # 2. Kelime ve karakter sınırları
    word_count = len(body.split())
    if word_count < 45 or word_count > allowed_max_words:
        violations.append(f"WORD_COUNT_OUT_OF_RANGE:{word_count}")
    if len(subject) > 60:
        violations.append(f"SUBJECT_TOO_LONG:{len(subject)}")

    # 3. Spam tetikleyici kelime taraması
    combined = f"{subject} {body}".lower()
    found_spam = [kw for kw in SPAM_TRIGGERS if kw in combined]
    if found_spam:
        violations.append(f"SPAM_TRIGGER_DETECTED:{','.join(found_spam)}")

    # 4. İlk soğuk temasta bağlantı (link) ve büyük harf bağırma (ALL CAPS) yasağı
    if URL_RE.search(body):
        violations.append("COLD_EMAIL_CONTAINS_RAW_URL")
    if sum(1 for w in subject.split() if len(w) > 3 and w.isupper()) > 0:
        violations.append("SUBJECT_ALL_CAPS_SHOUTING")

    # 5. Basit varlık tutarlılığı
    if recipient_first_name.lower() not in body.lower():
        violations.append("MISSING_RECIPIENT_NAME")

    return DeterministicCheckResult(passed=len(violations) == 0, violations=violations)
```

---

## 3. Katman 2: LLM-as-a-Judge Değerlendirme Rubriği

Deterministik kurallar "mesajın biçimsel olarak güvenli" olduğunu doğrular; ancak mesajın **olgusal olarak doğru**, **mantıksal olarak tutarlı** ve **insan gibi okunabilir** olup olmadığını yalnızca anlamsal bir yargıç değerlendirebilir.

**Kritik Tasarım İlkesi (Model Bağımsızlığı):** Yargıç (Judge) modeli, üretici (Generator) modelle aynı konuşma geçmişini paylaşmaz; ideal olarak farklı bir model ailesi (örn. üretici Claude Sonnet, yargıç GPT-4o veya tersi) seçilerek *kendi çıktısını beğenme önyargısı (self-preference bias)* önlenir.

### 3.1. Çok Boyutlu Puanlama Rubriği (1–5 Ölçeği)

| Boyut | Ağırlık | 1 (Kesin Red) | 3 (Sınırda / Revizyon) | 5 (Üretime Hazır) |
| :--- | :---: | :--- | :--- | :--- |
| **1. Factual Grounding (Olgusal Sadakat)** | **%40** | `AccountDossier` içinde olmayan bir iddia/rakam uydurulmuş | İddia dolaylı olarak çıkarılmış, kanıt zayıf | Her olgusal ifade kanıt alıntısıyla birebir örtüşüyor |
| **2. Signal-to-Value Relevance (Alaka)** | **%25** | Sinyal ile ürün önerisi arasında mantıksal bağ yok | Bağ kurulmuş ama genel geçer | Sinyal doğrudan ürünün somut mekanizmasına bağlanıyor |
| **3. Tone & Naturalness (Ton ve Doğallık)** | **%20** | Yapay zeka klişeleri, aşırı samimiyet veya robotik dil | Kabul edilebilir ama hafif şablon hissi var | Kıdemli bir mühendis/danışman yazmış gibi doğal ve sade |
| **4. Spam & Friction Risk (Spam/Sürtünme)** | **%15** | Agresif satış baskısı, aciliyet tuzağı, gereksiz uzunluk | CTA biraz ağır veya paragraf yoğun | Düşük sürtünmeli CTA, kısa, temiz, saygılı |

**Geçiş Kuralı (Veto Mekanizması):** Ağırlıklı toplam skor $\ge 4.2$ olsa bile, `factual_grounding < 4` ise mesaj **otomatik veto edilir**. Halüsinasyon, iyi bir üslupla telafi edilemez.

---

## 4. Değerlendirici-İyileştirici Döngüsü (Evaluator-Optimizer Loop)

Reddedilen bir mesajı körlemesine yeniden üretmek aynı hatayı tekrarlar. Yargıç, yapılandırılmış bir `critique` ve `actionable_fix` listesi döndürür; üretici yalnızca bu eksikleri düzelterek yeni taslağı oluşturur:

```python
from __future__ import annotations
from typing import Literal
from pydantic import BaseModel, Field

class JudgeVerdict(BaseModel):
    factual_grounding: int = Field(ge=1, le=5)
    signal_relevance: int = Field(ge=1, le=5)
    tone_naturalness: int = Field(ge=1, le=5)
    spam_friction_safety: int = Field(ge=1, le=5)
    hallucinated_claims: list[str] = Field(
        default_factory=list,
        description="AccountDossier kanıtlarında bulunmayan tüm ifadeler."
    )
    actionable_fixes: list[str] = Field(
        default_factory=list,
        description="Üretici modele verilecek somut düzeltme talimatları."
    )

    @property
    def weighted_score(self) -> float:
        return (
            0.40 * self.factual_grounding
            + 0.25 * self.signal_relevance
            + 0.20 * self.tone_naturalness
            + 0.15 * self.spam_friction_safety
        )

    @property
    def decision(self) -> Literal["APPROVE", "REVISE", "HARD_REJECT"]:
        if self.factual_grounding <= 2 or len(self.hallucinated_claims) > 0:
            return "REVISE"
        if self.factual_grounding >= 4 and self.weighted_score >= 4.2:
            return "APPROVE"
        return "REVISE"

def generate_with_guardrail_loop(
    dossier: dict,
    prospect: dict,
    max_retries: int = 2,
) -> dict:
    feedback_history: list[str] = []

    for attempt in range(max_retries + 1):
        draft = call_generator_llm(dossier, prospect, feedback=feedback_history)

        # Katman 1: Deterministik Bariyerler
        det_res = run_deterministic_guardrails(
            subject=draft.subject_line,
            body=draft.email_body,
            recipient_first_name=prospect["first_name"],
            company_name=prospect["company_name"],
        )
        if not det_res.passed:
            feedback_history.append(f"Deterministik ihlaller: {det_res.violations}")
            continue

        # Katman 2: LLM-as-a-Judge
        verdict: JudgeVerdict = call_judge_llm(dossier=dossier, draft=draft)
        if verdict.decision == "APPROVE":
            return {
                "status": "APPROVED_AUTO",
                "attempts": attempt + 1,
                "score": round(verdict.weighted_score, 2),
                "message": draft.model_dump(),
            }

        feedback_history.append(
            f"Deneme {attempt + 1} reddedildi (Skor={verdict.weighted_score:.2f}). "
            f"Halüsinasyonlar: {verdict.hallucinated_claims}. "
            f"Düzeltmeler: {verdict.actionable_fixes}"
        )

    # Maksimum deneme aşıldı: İnsan onay kuyruğuna (HITL) veya güvenli redde düş
    return {
        "status": "ROUTED_TO_HITL",
        "attempts": max_retries + 1,
        "feedback_history": feedback_history,
        "last_draft": draft.model_dump(),
    }
```

---

## 5. Human-in-the-Loop (HITL) Geri Düşüş Kuyruğu

Otonom sistemlerde %100 otomatik onay hedeflemek yanlış bir optimizasyondur. Doğru hedef, **yüksek güvenli mesajların %85–90'ını sıfır insan müdahalesiyle göndermek**, kalan sınırda vakaları veya stratejik Enterprise hesapları **HITL (Human-in-the-Loop)** kuyruğuna yönlendirmektir.

HITL yönlendirme kuralları:
1. **Retry Tükenmesi:** `max_retries` (2) sonunda hâlâ `APPROVE` alamayan mesajlar.
2. **Yüksek Değerli Hesap Koruması (VIP Gate):** Yıllık sözleşme değeri (ACV) potansiyeli `> $100K` olan Fortune 500 karar vericileri (C-Level) için yargıç onaylasa dahi Slack/Web UI üzerinden tek tıkla insan onayı istenir.
3. **Sürekli Kalibrasyon (Golden Dataset):** İnsanların HITL kuyruğunda yaptığı düzenlemeler (`diff`) haftalık olarak kaydedilir; bu örnekler hem yargıç promptunu kalibre etmek hem de üretici few-shot kütüphanesini güncellemek için kullanılır.

---

## 6. Değerlendirme Metrikleri ve Yargıç Kalibrasyonu

Yargıç modelinin kendisi de ölçülmezse zamanla sapma (judge drift) yaşar. Her ay 100 rastgele mesaj bir kıdemli GTM mühendisi/AE tarafından körlemesine etiketlenir ve yargıç ile insan arasındaki uyum ölçülür:

| Metrik | Tanım | Hedef Eşik |
| :--- | :--- | :--- |
| **Cohen's Kappa ($\kappa$)** | İnsan değerlendirici ile LLM-as-a-Judge arasındaki şans-düzeltmeli onay uyumu | $\kappa \ge 0.78$ |
| **False Approval Rate (FAR)** | Halüsinasyonlu veya kalitesiz olduğu hâlde yargıçtan geçen mesaj oranı | $< \%1.5$ |
| **First-Pass Approval Rate** | İlk denemede revizyona gerek kalmadan onaylanan mesaj oranı | $\%75 - \%88$ |
| **Retry Recovery Rate** | İlk denemede reddedilip 1–2 revizyonda onaylanan mesaj oranı | $\ge \%65$ |
| **HITL Escalation Rate** | İnsan kuyruğuna düşen toplam mesaj oranı | $\%5 - \%12$ |

---

## 7. Mühendislik Kontrol Listesi

- [ ] **İki Katmanlı Filtreleme:** Deterministik bariyerler (regex, kelime sayısı, spam kelimeleri, şablon sızıntısı) LLM yargıçtan önce çalışıyor.
- [ ] **Veto Kuralı:** `factual_grounding < 4` olan hiçbir mesaj ağırlıklı puanı ne olursa olsun otomatik onaylanmıyor.
- [ ] **Model Çeşitliliği:** Yargıç modeli, üretici modelden izole bir bağlamda (tercihen farklı model ailesiyle) çalıştırılıyor.
- [ ] **Sınırlı Yeniden Deneme:** Sonsuz döngü ve maliyet patlamasını önlemek için `max_retries <= 2` sınırı konuldu.
- [ ] **HITL Entegrasyonu:** Başarısız veya VIP segment taslaklar reddedilip kaybolmak yerine yapılandırılmış bir inceleme kuyruğuna düşüyor.
- [ ] **Periyodik İnsan Kalibrasyonu:** Aylık örneklem üzerinde Cohen's Kappa ($\kappa$) ve False Approval Rate ölçülerek yargıç rubriği güncel tutuluyor.
