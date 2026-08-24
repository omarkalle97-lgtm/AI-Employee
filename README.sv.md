# AI Employee — svensk produkt- och demoguide

AI Employee är en produktionsorienterad AI-medarbetare för hantering av potentiella kunder. Systemet upptäcker arbete, planerar nästa steg med en LLM, väljer verktyg dynamiskt, utför tillåtna interna åtgärder och lämnar känsliga beslut till en människa.

Den fullständiga tekniska dokumentationen på engelska finns i [README.md](README.md).

## Affärsproblem

Uppföljning av en potentiell kund omfattar ofta flera separata moment: förstå behovet, hitta korrekt företagsinformation, kvalificera kunden, skapa en uppgift, skriva ett relevant e-postutkast och invänta godkännande. AI Employee samlar detta i ett spårbart arbetsflöde.

## Så fungerar arbetsflödet

1. En potentiell kund registreras.
2. Kunden kvalificeras som het, varm eller kall.
3. Schemaläggaren identifierar säkert arbete och lägger det i arbetskön.
4. En Worker hämtar arbetsobjektet och startar AI-agenten.
5. LLM-planeraren väljer ett tillåtet verktyg utifrån mål och aktuell status.
6. Servern validerar argument och Policy Engine godkänner eller nekar åtgärden.
7. Agenten kan läsa data, använda RAG, skapa en uppgift eller skapa ett e-postutkast.
8. Agenten kan aldrig skicka via Gmail. Ett e-postutkast kräver mänskligt godkännande och en separat administratörsåtgärd.

Interna värden och API-kontrakt är fortsatt engelska, exempelvis `read_only`, `internal_write`, `Pending`, `Hot` och verktygsnamn som `create_email_draft`. Gränssnittet visar professionella svenska etiketter utan att ändra lagrade värden eller integrationer.

## RAG

Företagsinformationen delas upp i mindre avsnitt och representeras av embeddings. Vid en fråga skapas en embedding för frågan, likhet beräknas och endast relevanta avsnitt skickas till modellen. Om underlaget saknar svaret ska systemet säga att informationen inte finns i företagets tillgängliga underlag.

## Säkerhet

- Fördefinierad verktygslista och strikt argumentvalidering.
- Behörighetslägen för endast läsning och interna skrivningar.
- Policykontroll före varje verktygskörning.
- Högst åtta agentsteg per körning.
- Skydd mot dubbletter för uppgifter, utkast och arbetsobjekt.
- Gmail-sändning finns inte bland agentens verktyg.
- Autentisering, RBAC, CSRF-skydd, rate limiting och aktivitetslogg.
- `DEMO_MODE=true` blockerar Gmail-sändning i servern, inte bara i gränssnittet.

## Säker lokal demo

Använd en separat tillfällig databas och syntetiska adresser under `example.invalid`:

```bash
DEMO_DATA_DIR="$(mktemp -d /tmp/ai-employee-demo.XXXXXX)"
export DATA_DIR="$DEMO_DATA_DIR"
export DEMO_MODE=true
export SESSION_SECRET="$(python -c 'import secrets; print(secrets.token_urlsafe(48))')"
python -m scripts.seed_demo
```

Skapa en separat demo-administratör utan att skriva lösenordet i kommandoradshistoriken:

```bash
export BOOTSTRAP_ADMIN_EMAIL='demo-admin@example.invalid'
read -s BOOTSTRAP_ADMIN_PASSWORD
export BOOTSTRAP_ADMIN_PASSWORD
python -m scripts.create_admin
unset BOOTSTRAP_ADMIN_PASSWORD
python -m scripts.run_web
```

Öppna `http://127.0.0.1:8000/login`.

## Förslag på manuell demonstration

1. Logga in och visa Översikt.
2. Jämför heta, varma och kalla potentiella kunder.
3. Visa Uppgifter och E-postutkast.
4. Kör AI-agenten i `read_only` och visa att inga poster skapas.
5. Kör en intern uppföljning och visa dynamiska verktygsval.
6. Visa Policy Engine och aktivitetsloggen.
7. Visa Arbetskön och dess skydd mot dubbletter.
8. Visa att ett nytt utkast stannar för mänskligt godkännande.
9. Försök inte skicka verklig e-post. I demoläge ska servern svara med HTTP 403.

## Begränsningar

- SQLite är avsett för portfolio och mindre installationer på en värd.
- Rate limiting är lokalt per process.
- Gmail OAuth kräver manuell konfiguration.
- Utvärderingssviten är fortfarande relativt liten.
- LLM-planering är icke-deterministisk; serverns policyer begränsar konsekvenserna.
- PostgreSQL, Redis, MFA och större adversarial evaluation-dataset är framtida förbättringar.
