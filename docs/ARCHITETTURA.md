# Come e organizzato il progetto

L'applicazione resta locale: React mostra i risultati, FastAPI coordina le
operazioni e SQLite conserva impostazioni tecniche, indice e cronologia.
Non serve una cartella per ogni singola funzione: i moduli seguono le
responsabilita, mantenendo i nomi del progetto originale.

## Backend

| Moduli | Responsabilita |
| --- | --- |
| `main.py` | Endpoint, conferme, dipendenze e ciclo di vita del servizio |
| `config.py`, `scan_settings.py` | Configurazione e salvataggio atomico delle preferenze |
| `init_db.py` | Connessioni, schema principale, indici, trigger e migrazioni |
| `scanner.py`, `scan_control.py` | File inattivi, duplicati, avanzamento e annullamento |
| `daily_schedule.py`, `policies.py` | Prenotazione giornaliera e policy opzionali |
| `space.py`, `space_state.py`, `space_actions.py` | Inventario, confronti e azioni sui file grandi |
| `empty_items.py` | File da 0 byte e cartelle vuote: ricerca a fine scansione, cestino e Tieni |
| `protection.py`, `file_access.py`, `duplicate_choices.py` | Eccezioni, dati interni protetti, disponibilita e copia da conservare |
| `audit.py`, `audit_queries.py`, `simulations.py` | Storico, filtri, statistiche e conferma delle simulazioni |
| `backup.py`, `file_snapshot.py`, `runtime.py` | Backup coerenti, impronte dei file e operazioni serializzate |
| `local_security.py`, `trash.py`, `reveal.py`, `picker.py` | Protezioni HTTP e integrazioni con il sistema operativo |

Lo schema delle funzioni aggiunte resta vicino al modulo che lo usa
(`SPACE_DDL`, `DAILY_DDL`, `CHOICES_DDL`, `BACKUP_DDL`, `EMPTY_DDL`). `init_db.py` li
riunisce e applica le migrazioni: nessun endpoint deve creare tabelle.
Le definizioni SQL e i passaggi meno ovvi sono commentati in italiano,
spiegando soprattutto perche esiste un controllo.

La scelta delle sottocartelle viene salvata insieme alle cartelle e letta
alla scansione, senza riavvio. Il cambio e bloccato durante una scansione;
collegamenti e junction non vengono attraversati nei percorsi discendenti.

`inactivity.py` raccoglie le verifiche condivise da scanner, azioni manuali,
policy e conferma delle simulazioni. Le proposte riguardano solo file singoli:
le date delle cartelle non permettono di giudicare l'uso del contenuto.
Gli endpoint in scrittura rispondono subito con 409 se un'altra operazione
detiene il lock; i job interni mantengono invece l'attesa serializzata.

## Database

| Tabelle | Cosa conservano e perche |
| --- | --- |
| `items`, `notifications` | Candidati e decisioni; una sola notifica aperta per elemento |
| `duplicates`, `duplicate_choices` | Gruppi per contenuto e scelta esplicita del percorso da conservare |
| `exceptions` | Protezioni permanenti; il nome visualizzato e distinto dalla chiave tecnica |
| `audit_logs` | Eventi aggiunti senza riscrivere la storia; collegamento univoco fra simulazione e azione reale |
| `space_runs`, `space_files`, `space_roots`, `space_groups` | Inventari confrontabili: file da 1 MB in su salvati singolarmente, totali per cartella comprensivi dei file piccoli, gruppi presenti |
| `space_actions` | Idempotenza per percorso, dimensione, data e modalita |
| `empty_items` | Elementi vuoti dell'ultima scansione; ricostruita a ogni scansione, le scelte Tieni diventano eccezioni |
| `daily_scans` | Un tentativo automatico per giorno e fuso, anche dopo un riavvio |
| `db_backups`, `backup_policy`, `managed_backups` | Registro delle copie, limite locale e identificazione delle sole copie rimovibili |

SQLite usa WAL e chiavi esterne abilitate su ogni connessione applicativa.
I trigger propagano le decisioni delle notifiche e aggiornano i duplicati
orfani. Le cancellazioni delle vecchie misurazioni propagano alle righe
figlie, non al log delle operazioni.

Gli indici seguono le query effettive: percorso univoco, hash/stato,
timestamp, ultima decisione per percorso e dimensione per misurazione.
Un indice separato sul percorso gia UNIQUE e uno sull'hash gia coperto
dal composto non vengono mantenuti due volte. `PRAGMA optimize` viene
eseguito all'inizializzazione. Non viene lanciato un VACUUM automatico:
riscrivere tutto il database a ogni avvio sarebbe un costo inutile.

La versione dello schema impedisce di aprire un database piu recente con
codice vecchio. Gli aggiornamenti sono ripetibili e non resettano i dati.
Il registro delle operazioni resta append-only nel normale funzionamento;
la riparazione delle vecchie simulazioni e uno strumento separato e manuale.

## Frontend

`storage_optimazer.jsx` resta il punto di composizione originale. Le viste
sono separate in componenti: duplicati, cronologia, eccezioni, statistiche,
spazio e impostazioni. `useStorageData.js` coordina gli aggiornamenti e
conserva l'ultimo dato valido in caso di errore, segnalando il problema.
I filtri riguardano solo la cronologia e vengono applicati dal database.
Il tema e in `frontend/src/style.css`; `frontend/vite.config.js` configura
la compilazione e limita il server al computer locale. Le risposte personali
del backend non vengono conservate nella cache HTTP.

La navigazione conserva etichette visibili anche su schermi piccoli e
supporta tastiera e lettori di schermo. La scadenza compare solo quando
la pulizia automatica e effettivamente attiva. Nessuna simulazione viene
presentata come spazio liberato.

Le sezioni sono schede in un menu laterale a gruppi (verticale da 768 px,
orizzontale sotto); le frecce e Home/Fine spostano la selezione. I riquadri
con i numeri principali aprono la sezione collegata.

Le finestre Cartelle e Backup sono indipendenti; i loro comandi sono in
fondo al menu laterale (in alto nelle finestre strette). `useDialogDismiss.js` gestisce clic
esterno ed Esc nello stesso modo per entrambe. La finestra decide se
chiedere conferma per modifiche non salvate o attendere un salvataggio.

## Cartelle di supporto

- `tools/`: strumenti manuali e riutilizzabili, come l'ispezione del DB.
- `docs/`: descrizione delle responsabilita e del funzionamento interno.
- `frontend/public/`: icona dell'app in SVG, PNG e ICO; file statici del browser.
- `data/`, `log/`, `backups/`: dati locali creati durante l'uso, esclusi da Git.

Non rinominiamo file o cartelle solo per uniformarne il nome: preserviamo
gli import e i punti di avvio originali, separando invece le responsabilita.

Un file breve e utile quando isola una responsabilita riutilizzabile o
testabile: per esempio l'annullamento di una scansione e distinto dalla
sincronizzazione delle operazioni. Non accorpiamo moduli solo per il numero
di righe. `runtime.py` raccoglie invece i controlli condivisi del processo:
lock e configurazione dei messaggi, senza configurazioni duplicate nei moduli.

I log applicativi usano data e ora del fuso configurato e livelli leggibili.
`log/backend.log` e in UTF-8, limitato a 5 MB con tre copie precedenti.
Le conferme delle operazioni vengono emesse dopo il commit; le richieste
automatiche di aggiornamento dell'interfaccia non riempiono il terminale.

## Limiti da conoscere

- Il servizio deve ascoltare solo su loopback, non su una rete pubblica.
  Host e origini del browser sono controllati; non e un sistema con account
  o autenticazione per utenti remoti. I programmi locali possono chiamare le API.
- Cestino e SQLite non condividono una transazione: un arresto improvviso
  tra lo spostamento e il commit puo richiedere una verifica nel cestino
  di sistema. Il backup del database non contiene copie dei file personali.
- I controlli sui file riducono le operazioni su risultati obsoleti, ma non
  bloccano le modifiche effettuate da altri programmi sul filesystem.
- Il ripristino automatico e specifico di Windows. I provider cloud e i
  dischi rimovibili richiedono anche verifiche reali sui dispositivi usati.
- L'accesso/modifica suggerisce inattivita, non dimostra che un file sia inutile.

## Verifiche

Dalla radice del progetto:

```powershell
.venv/Scripts/python.exe -m tools.inspect_database
```

Dalla cartella `frontend`:

```powershell
node --test src/fileFilters.test.js
node --test src/dialogDismiss.test.js
npm run build
```

I test frontend verificano filtri e riconoscimento dei clic esterni alle finestre.
L'ispezione del database usa una connessione in sola lettura e riporta
integrita, chiavi esterne, conteggi e piani delle query senza scandire il disco.
