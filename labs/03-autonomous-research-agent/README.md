# Lab 03: Otonom Araştırma Ajanı ve LLM-as-a-Judge Guardrail Mimarisi

Bu lab, GTM (Go-To-Market) mühendisliğinde yüksek kaliteli, halüsinasyonsuz ve kanıta dayalı (grounded) kişiselleştirilmiş iletişim üretmek için **durumlu döngüsel ajan mimarisini** (`research -> extract_profile -> synthesize_message -> deterministic_guardrails -> llm_judge -> approve | revise_loop | escalate_hitl`) uygular.

## Mimari Genel Bakış

```
                ┌──────────────┐
                │   research   │  (BM25 + Metadata Hibrit Arama)
                └──────┬───────┘
                       ▼
              ┌─────────────────┐
              │ extract_profile │  (Pydantic v2 Yapısal Çıkarım)
              └────────┬────────┘
                       ▼
           ┌──────────────────────┐
     ┌────►│  synthesize_message  │  (Kanıta Dayalı Mesaj Üretimi)
     │     └──────────┬───────────┘
     │                ▼
     │     ┌──────────────────────────┐
     │     │ deterministic_guardrails │  (Spam, {{Placeholder}}, Uzunluk, Atıf)
     │     └──────────┬───────────────┘
     │                ▼
     │       ┌──────────────┐
     │       │  llm_judge   │  (Grounding, Relevance, Tone, Conciseness)
     │       └──────┬───────┘
     │              │
     │    ┌─────────┼──────────┐
     │    ▼         ▼          ▼
     │ [Revize]  [Onayla]  [HITL Eskalasyon]
     └────┘     (approved) (max_attempts aşıldı)
```

## Bileşenler

- `src/schemas.py`: Katı **Pydantic v2** veri sözleşmeleri (`ResearchDocument`, `CompanyProfile`, `OutreachDraft`, `GuardrailViolation`, `JudgeVerdict`, `AgentState`).
- `src/retriever.py`: Şirket istihbarat belgeleri (yıllık rapor, iş ilanları, teknik blog, haberler) üzerinde çalışan **BM25 + metadata/anahtar kelime** hibrit arama motoru. Her belge benzersiz `doc_id` ile izlenebilir.
- `src/guardrails.py`: Deterministik koruma duvarı (`DeterministicGuardrails`). Yasaklı spam/buzzword ifadelerini, karakter/kelime sınırlarını, unutulmuş şablon yer tutucularını (`{{FirstName}}`, `[INSERT ...]`), atıf (citation) doğrulamasını ve kişiselleştirme özgüllüğünü denetler.
- `src/judge.py`: `LLMAsAJudge` arayüzü:
  - `RuleAndGroundingJudge`: Çevrimdışı testler ve deterministik değerlendirme için grounding, alaka düzeyi, ton ve özlülük puanlayıcısı (0.0–1.0).
  - `OpenAICompatibleJudge`: Canlı OpenAI / Anthropic uyumlu API uç noktaları için `httpx` tabanlı üretim adaptörü.
- `src/graph.py`: LangGraph `StateGraph` düğüm/kenar yürütmesini modelleyen `AutonomousResearchWorkflow` döngüsel iş akışı motoru. Maksimum revizyon sayısına (`max_attempts`) ulaşıldığında güvenli biçimde **Human-in-the-Loop (HITL)** kuyruğuna yönlendirir.
- `demo.py`: Dış API anahtarı gerektirmeden tam araştırma -> red -> revizyon -> onay ve HITL eskalasyon akışını gösteren komut satırı demosu.

## Kurulum

```bash
cd labs/03-autonomous-research-agent
pip install -r requirements.txt
```

## Kullanım

CLI demosunu çalıştırın:

```bash
python demo.py
```

## Testler

Tüm birim ve entegrasyon testleri dış ağ çağrısı veya API anahtarı olmadan çalışır:

```bash
pytest -v
```
