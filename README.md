# Storage Optimizer

Applicazione locale per analizzare lo spazio su disco, trovare duplicati e individuare file inattivi.
L'interfaccia si apre nel browser; scansioni, database e impostazioni restano sul proprio computer.

## Per chi vuole solo usarlo (Windows)

Non serve installare Python o Node.js.

1. Aprire la pagina [Releases](https://github.com/Simoneeeee1/Storage-Optimizer/releases) e scaricare **Storage-Optimizer-Setup.exe** dall'ultima versione.
2. Aprirlo: l'installazione e automatica, non chiede i permessi di amministratore e crea l'icona sul desktop e nel menu Start.
3. Avviare **Storage Optimizer** dall'icona. Il programma si apre in una finestra propria; chiudendola, il programma si arresta.

Al primo avvio Windows potrebbe mostrare "PC protetto", perche l'app non e firmata digitalmente: scegliere **Ulteriori informazioni** e poi **Esegui comunque**. Database, log e backup vengono salvati in `%LOCALAPPDATA%\StorageOptimizer`, solo su quel computer, e restano anche se si disinstalla il programma.

Per includere sottocartelle, altri dischi e altre cartelle nelle proposte e nei duplicati, usare **Cartelle da analizzare** in fondo al menu a sinistra (nelle finestre strette, l'icona della cartella aperta in alto).

Le istruzioni seguenti servono a chi vuole modificare il codice.

---

## Funzionamento

Il menu a sinistra raccoglie le sezioni in tre gruppi: **Da decidere** (Proposte, Duplicati, Vuoti, con il numero di elementi in attesa), **Il tuo disco** (Spazio, Statistiche) e **Registro** (Cronologia, Eccezioni). In fondo al menu ci sono Cartelle da analizzare, Backup e l'interruttore Simulazione/Reale, che diventa rosso in modalita reale. In alto, accanto al nome della sezione, c'e il pulsante **Scansiona ora**. Quattro riquadri mostrano sempre gli elementi da decidere, lo spazio spostato, lo spazio ora nel cestino e gli elementi mantenuti; cliccandoli si apre la sezione collegata. Nelle finestre strette il menu passa in alto.

- **Proposte:** singoli file inattivi da almeno 120 giorni, sopra la dimensione minima scelta. Le cartelle non vengono proposte per inattivita. Si possono ordinare per dimensione o per data di ultimo utilizzo, filtrare per tipo (video, archivi, immagini, documenti) e gestire tutte insieme.
- **Duplicati:** copie con contenuto identico, con scelta del file da conservare. I gruppi con piu spazio recuperabile compaiono per primi; un pulsante sposta tutte le copie extra, lasciando in ogni gruppo quella da conservare.
- **Spazio:** cartelle e file piu grandi, spazio libero e novita rispetto alla scansione precedente.
- **Vuoti:** file da 0 byte e cartelle senza nulla dentro (o con sole cartelle vuote). Non liberano spazio ma fanno ordine. Non vengono proposti le cartelle scelte per l'analisi, le cartelle direttamente dentro la cartella utente o la radice di un disco, gli elementi nascosti o di sistema e i file vuoti che servono ai programmi (`__init__.py`, file `.lock`, `desktop.ini`). Prima dello spostamento si controlla che l'elemento sia ancora vuoto; scegliere Tieni lo aggiunge alle eccezioni.
- **Eccezioni:** file e cartelle da proteggere dalla pulizia.
- **Cronologia e statistiche:** operazioni simulate e reali, filtri e andamento nel tempo.

Il programma parte in **simulazione**, senza spostare file. La modalita reale si attiva dall'interfaccia e usa il cestino di sistema, senza svuotarlo automaticamente. In modalita reale ogni spostamento chiede conferma mostrando nome, percorso e dimensione del file; anche togliere una protezione chiede conferma. Ripristinare un file proposto per inattivita lo aggiunge alle eccezioni, come la scelta Mantieni. Su Windows e disponibile il ripristino dei file spostati dal programma, finche sono ancora nel cestino.

La scansione puo essere avviata manualmente oppure ogni giorno alle **01:00**, nel fuso Europe/Rome. Per la scansione automatica il computer e il backend devono essere attivi; gli appuntamenti persi vengono recuperati alla successiva apertura.

Per impostazione predefinita, la ricerca di duplicati e file inattivi riguarda il primo livello delle cartelle selezionate. Dalle impostazioni delle cartelle si possono includere anche le sottocartelle, senza riavviare il programma; la scelta vale anche per le scansioni automatiche. La vista Spazio misura sempre anche le sottocartelle. La cronologia ha filtri propri, che non modificano la scansione.

---

## Requisiti

- **Python 3.10+**
- **Node.js 22 o successivo, con npm**: serve solo per costruire l'interfaccia (la prima volta o dopo modifiche al frontend), non per usare il programma
- Su Windows, **winshell e pywin32** per il ripristino dal cestino

---

## Installazione

Scaricare il progetto da [GitHub](https://github.com/Simoneeeee1/Storage-Optimizer) con **Code > Download ZIP**, estrarre l'archivio e aprire un terminale nella cartella che contiene `README.md` e `Avvia.cmd`.

In alternativa, con Git installato:

```powershell
git clone https://github.com/Simoneeeee1/Storage-Optimizer.git
cd Storage-Optimizer
```

Dalla cartella principale, su Windows:

```powershell
# Crea l'ambiente Python e installa le dipendenze
python -m venv .venv
.venv\Scripts\python.exe -m pip install -r requirements.txt
.venv\Scripts\python.exe -m pip install winshell pywin32

# Installa il frontend
npm --prefix frontend install
```

Su macOS e Linux usare il Python dell'ambiente virtuale in `.venv/bin/python` e omettere le dipendenze specifiche di Windows. Il ripristino automatico e disponibile solo su Windows.

---

## Avvio

### Avvio semplice su Windows

Dopo l'installazione, aprire **Avvia.cmd**. Avvia un solo processo (il backend, che serve anche l'interfaccia) e apre [127.0.0.1:8000](http://127.0.0.1:8000/). Al primo avvio, o dopo modifiche al frontend, costruisce l'interfaccia con `npm run build`: Node.js serve solo per questo passaggio.

Questa modalita e pensata per chi sviluppa: le dipendenze devono essere gia presenti. Chi vuole solo usare il programma puo scaricare l'installatore dalla pagina Releases. Chiudere il browser non arresta il server.

### Avvio per sviluppo

Per modificare l'interfaccia con aggiornamento automatico della pagina, aprire due terminali dalla cartella principale e usare [127.0.0.1:5173](http://127.0.0.1:5173/):

```powershell
# Backend: crea o aggiorna automaticamente il database
.venv\Scripts\python.exe -m uvicorn backend.main:app --host 127.0.0.1 --port 8000
```

```powershell
# Frontend
npm --prefix frontend run dev -- --host 127.0.0.1 --port 5173 --strictPort
```

Il backend deve rimanere accessibile soltanto dal computer locale, non da una rete pubblica.

---

## Configurazione

Cartelle, dimensione minima, modalita e conservazione dei backup si modificano dall'interfaccia. Le altre impostazioni sono in `backend/config.py`.

| Parametro | Predefinito | Descrizione |
| --- | --- | --- |
| `DRY_RUN` | `True` al primo avvio | Simulazione, modificabile dall'interfaccia |
| `FILE_THRESHOLD_DAYS` | `120` | Soglia di inattivita |
| `RECURSIVE` | `False` al primo avvio | Sottocartelle per duplicati e file inattivi, modificabile dall'interfaccia |
| `AUTO_DELETE_EXPIRED` | `False` | Policy opzionale di pulizia delle proposte scadute |
| `SCAN_TIMEZONE` | `Europe/Rome` | Fuso della scansione giornaliera |

---

## Dati e sicurezza

Il database SQLite si trova in `data/system_transparency.db`. Prima delle pulizie reali viene creata una copia in `backups/`; il limite iniziale e di 10 nuove copie automatiche, modificabile dall'interfaccia. Le copie precedenti all'introduzione del limite restano escluse dalla rotazione. La vista Spazio salva singolarmente solo i file da 1 MB in su; i file piu piccoli entrano nei totali per cartella, cosi il database resta di pochi MB.

Le istruzioni SQL sono nel codice Python, a partire da `backend/init_db.py`. All'avvio creano le tabelle dentro il file `.db` sul disco locale: non serve installare un server SQL separato. Il codice dello schema puo essere pubblicato; il database personale no. Database e log contengono percorsi e nomi di file e non sono cifrati.

Questi dati, comprese le copie di backup, vanno protetti con l'accesso al proprio account e, se necessario, con la cifratura del disco del sistema operativo. L'esclusione da Git evita la pubblicazione involontaria dei file locali, ma non ne cifra il contenuto.

I messaggi del backend indicano fasi della scansione, risultati e operazioni confermate, distinguendo simulazione e reale. Sono salvati anche in `log/backend.log`, con rotazione automatica per limitarne la dimensione.

**Il backup del database contiene indice e storico, non i file personali.** Spostare un file nel cestino non significa aver liberato spazio sul disco.

Cartelle non raggiungibili e file solo online non vengono trattati come file eliminati. Le cartelle tecniche (`node_modules`, `.git`, ambienti Python, `AppData`, cache) non vengono mai proposte ne trattate come duplicati. Le cartelle sincronizzate con OneDrive, Dropbox e simili vengono segnalate: spostare un file nel cestino lo elimina anche online. Il riquadro "Ora nel cestino" indica quanto spazio occupa il cestino di sistema, che si libera solo svuotandolo. La cartella del programma (codice, database, impostazioni, log e backup) e protetta dalla pulizia. Collegamenti simbolici e fisici non vengono considerati copie duplicate, e la lettura dei file per gli hash non altera la data di ultimo accesso usata per l'inattivita.

Le verifiche sui file riducono il rischio di agire su risultati obsoleti, ma non sostituiscono un backup dei propri documenti. Un arresto durante uno spostamento puo richiedere un controllo nel cestino di sistema.

Le proposte vengono ritirate quando il file non rispetta piu le soglie. Prima dello spostamento si ricontrollano inattivita e dimensione, e dopo il backup si verifica che il file non sia cambiato. Le date di accesso e modifica dipendono dal sistema operativo: sono indizi, non una prova certa di inutilizzo. La pulizia automatica resta disattivata per impostazione predefinita.

---

## Struttura del progetto

```text
Storage-Optimizer/
|-- backend/       # API, scansioni, database e integrazioni di sistema
|-- frontend/      # Interfaccia React e risorse grafiche
|-- tools/         # Strumenti manuali di controllo
|-- packaging/     # Costruzione del programma Windows per utenti (PyInstaller)
|-- desktop/       # Finestra Electron e installatore Windows
|-- tests/         # Regressioni backend con database e file temporanei
|-- docs/          # Documentazione tecnica
|-- data/          # Database e impostazioni locali
|-- backups/       # Copie del database
|-- log/           # Log locali
|-- Avvia.cmd      # Avvio semplice su Windows
|-- Avvia.ps1      # Coordinamento dei server
|-- requirements.txt
|-- README.md
```

`data/`, `backups/`, `log/` e gli ambienti locali sono esclusi da Git. Prima di pubblicare, controllare che non siano inclusi dati personali o credenziali.

La mappa dei moduli, delle tabelle e dei controlli e in [Architettura](docs/ARCHITETTURA.md). Le API sono consultabili su [127.0.0.1:8000/docs](http://127.0.0.1:8000/docs) quando il backend e attivo.

---

## Pubblicare una nuova versione per gli utenti

Il file `.github/workflows/release.yml` costruisce il programma su una macchina Windows di GitHub, lo prova, crea l'installatore con Electron e lo allega alla pagina Releases. Si avvia creando un tag di versione:

```powershell
git tag v1.0.3
git push origin v1.0.3
```

In alternativa: GitHub, scheda **Actions**, **Build Windows app**, **Run workflow** (in questo caso l'installatore si scarica dalla pagina dell'esecuzione, non da Releases).

Costruzione locale, su Windows: `npm --prefix frontend run build`, poi `pyinstaller packaging/StorageOptimizer.spec`, poi `npm --prefix desktop ci` e `npm --prefix desktop run dist`. Per provare solo la finestra: `npm --prefix desktop start` con il backend gia attivo su 127.0.0.1:8000.

---

## Verifiche

```powershell
.venv\Scripts\python.exe -m tools.inspect_database
.venv\Scripts\python.exe -m unittest discover -s tests -v
node --test frontend/src/fileFilters.test.js frontend/src/dialogDismiss.test.js
npm --prefix frontend run build
```

I test backend verificano proposte obsolete, protezioni, controlli prima dello spostamento, elementi vuoti e concorrenza, usando database temporanei e un cestino simulato nei test. I test frontend verificano filtri e riconoscimento dei clic esterni alle finestre. Queste prove non garantiscono il comportamento di ogni dispositivo, cestino o provider cloud.

---

## Risorse grafiche

L'icona dell'app e disponibile in SVG, PNG e ICO dentro `frontend/public/`.
E un adattamento di [HardDrive di Lucide](https://lucide.dev/icons/hard-drive); attribuzione e licenza sono in [THIRD_PARTY_NOTICES.md](THIRD_PARTY_NOTICES.md).
