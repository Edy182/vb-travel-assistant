# Viajes Bumeran Polaris - AI Travel Assistant

## Overview
AI-powered WhatsApp chatbot that handles client intake, structures quote requests,
notifies agents to check provider platforms, and generates quotation PDFs.

## Tech Stack
- **Language:** Python
- **LLM:** Google Gemini API (free tier for testing, swap to Claude for production)
- **Messaging:** WhatsApp Business Cloud API (via Meta Business Suite)
- **Database:** Google Sheets initially, then PostgreSQL later
- **PDF Generation:** Python library (reportlab or weasyprint)

## Roadmap

### V1 - Human in the Loop (current)
- WhatsApp AI chatbot speaks Spanish
- Handles full client conversation (destination, dates, travelers, budget, preferences)
- Notifies agent via WhatsApp with structured request + which platforms to check
- Agent checks platforms manually, inputs prices
- AI generates PDF quotation and sends to client

### V2 - API Integrations
- Contact providers for API access: Travel Inn, Expedia TAAP, Hotel DO, Xiinbal
- Automate price fetching for providers that offer APIs
- Remaining providers stay human-in-the-loop

### V3 - Full Automation
- Build scrapers (Playwright) for providers without APIs
- Full end-to-end automation
- Marketing campaign integration

## Provider Platforms
1. Travel Inn
2. Expedia TAAP
3. Hotel DO
4. Xiinbal
5. Barcelo Pro
6. RIU PRO
7. ~15+ others

## Conversation Flow (Spanish)
1. Client: "Hola, quiero cotizar un viaje"
2. Bot: Asks destination, dates, number of travelers
3. Bot: Asks budget range, all-inclusive?, flights needed?
4. Bot: Asks any hotel/brand preference
5. Bot: "Perfecto, te preparo tu cotización en unos minutos"
6. Bot notifies AGENT with structured request + which platforms to check
7. Agent checks platforms, inputs prices into system
8. Bot generates PDF quotation and sends to client on WhatsApp

## Architecture Diagram

```
[Client WhatsApp]
      ↕ (WhatsApp Cloud API)
[Python Backend Server]
      ↕
[Google Gemini API] ← conversation logic
      ↕
[Google Sheets] ← package catalog, price history
      ↕
[Agent Notification] → WhatsApp message to agent
      ↕
[PDF Generator] → quotation document
      ↕
[Client WhatsApp] ← sends final quote
```

## Costs (estimated monthly at low volume)
- WhatsApp API: ~$10-50/month
- LLM API: $0 (Gemini free tier) → ~$5-20/month (Claude production)
- Hosting: ~$5-10/month
- Database: $0 (Google Sheets) → ~$5/month (PostgreSQL later)
