# Hybrid AI-Måltidsplanlegging (Dynamiske Maler)

Dette er spesifikasjonen for å løse utfordringen med kaloritetthet (volum på diett) og tilpasning til medisinske tilstander (diabetes, jernmangel, etc.), uten å miste "menneskeligheten" og tryggheten vi får fra de faste oppskriftene.

## Problemet
Slik det er i dag, skalerer appen hardkodede oppskrifter (f.eks. med nøtter og olivenolje) lineært opp og ned. For vektnedgang ("cut") vil dette føre til at brukeren får altfor små porsjoner av mat fordi nøttene og oljen spiser opp kaloribudsjettet. I tillegg kan ikke en hardkodet fil ta hensyn til opplastede dokumenter som ber om "lavkarbo", "diabetes-vennlig" eller "jernrik" mat for en spesifikk blodprøve.

## Løsningen: AI-Modifiserte Maler
Vi beholder de gode, håndskrevne rettene fra `fitness_meals.py` som en streng "startblokk" for AI-en. Men i stedet for at AI-en bare returnerer navnet på måltidet den har plukket ut, ber vi den *endre ingredienslisten og tilberedningsmåten* for å skreddersy den nøyaktig til brukerens mål og sykdommer.

Eksempel:
1. AI plukker "Luksus Havregrøt" fra vår database.
2. AI oppdager at brukeren vil **gå ned i vekt** og har **diabetes** i følge sine legedokumenter.
3. AI modifiserer malen dynamisk: 
   - Fjerner banan (høyGI-karbo) og nøtter (mye kalorier i lite volum).
   - Bytter det ut med cottage cheese i grøten (ekstra mettende proteinvolum) pluss en stor mengde bær (lavkalorivolum).
4. Vår backend tar denne "modifiserte malen" og kjører makroberegningen og 5-grams avrundingen på de nye ingrediensene!

## User Review Required

> [!IMPORTANT]
> **Genereringstid og Kostnad**
> Før returnerte AI-en kun navnet på rettene, noe som gikk ekstremt raskt (1-2 sekunder). Hvis AI-en nå må returnere fulle ingredienlister med gram for totalt 28 måltider (4x7), vil JSON-responsen bli mye større. Dette kan ta kanskje 4–8 sekunder å generere med Groq/Gemini, men vil gi en massiv forbedring i kvalitet. Er det akseptabelt at genereringen tar litt lengre tid?

> [!CAUTION]
> AI-hallusinasjoner på ingredienser. Når vi slipper AI-en fri til å modifisere rettene, kan vi få en liten økning i "rare ingredienser" av og til. Vi vil instruere AI-en veldig strengt til å holde seg realistisk og bruke vanlige, gjenbrukbare råvarer. 

## Proposed Changes

### main.py
#### [MODIFY] main.py
Endring i system prompten for mat-genereringen:
- Fjerne `BRUK KUN EKSAKTE NAVN FRA LISTEN OVER!`.
- Instruere AI-en: "Bruk rettene fra databasen som et FUNDAMENT. Men du HAR LOV til å endre innholdet i listene ("ingredients") for å passe brukerens medisinske situasjon og volum (vektnedgang = mye volum/mindre fett, vektoppgang = lite volum/mye fett)."
- Be AI-en returnere komplett JSON-tre for alle måltider (name, prep, ingredients).
- Oppdatere parsing-logikken i backend for å mate AI-ens skreddersydde templates rett inn i vår lokale makro-skalerer.

### fitness_meals.py
#### [MODIFY] fitness_meals.py
- Minimal endring her, vi beholder den som vår "kokebok" med fundamentale baser AI-en kan bygge videre på.

## Open Questions

1. **AI "Frihet"**: Skal AI-en få lov til å finne på *helt egne* måltider hvis brukeren for eksempel har helt ekstreme allergier der ingen av malene passer, eller skal den *alltid* tvinges til å ta utgangspunkt i en lokal mal?

## Verification Plan

### Manual Verification
- Teste systemet med et ekstremt mål ("Ned i vekt, 1500 kcal, diabetes dokument lastet opp") og verifisere at JSON-planen som bygges inneholder volum-fokusert mat, uten bananer, og at databasen skalerer makroene perfekt til 5 gram.
- Teste at fallback-rotasjonen (den uten AI) fortsatt virker feilfritt hvis AI-en går ned/krasjer.
