# TRUGVOX 5-minute pitch and demo (ZENITH '26, RT-05)

| Part | Time | Mode |
|---|---|---|
| 1. Introduction | 0:00 to 1:00 | Launcher page |
| 2. Model 1 (ZENITH rules) | 1:00 to 2:30 | Offline · Model 1 |
| 3. Model 2 (all Indian languages) | 2:30 to 4:00 | Offline · Model 2 |
| 4. Online | 4:00 to 5:00 | Online (API) |

Every number in this script is a measured result: Model 1 from its README (5-fold, out-of-fold, official
`evaluate.py` formulas), Model 2 from its README (5-fold and held-out sets). Do not quote any other number.

## Before you go on stage (10 minutes earlier)

1. Start the launcher if it is not running:
   `.venv\Scripts\python.exe scripts\launcher.py` (from the TRUGVOX folder).
2. Open http://127.0.0.1:8765 and click **Open** on **Offline · Model 1**. Wait for the dashboard (about 30 s).
3. Copy the operator token, paste it, click **Unlock workspace**:
   `Get-Content "$HOME\.trugvox\operator.token" | Set-Clipboard`
4. Open these browser tabs, in this order:
   1. Dashboard: http://127.0.0.1:8000/
   2. Call Centre portal: http://127.0.0.1:8000/feedback/call-centre
   3. Online review portal: http://127.0.0.1:8000/feedback/online
   4. Department Portal: http://127.0.0.1:8000/departments
5. Open a PowerShell window, ready for the live detector run in Part 2:
   ```
   cd "$HOME\.trugvox\models\model1"
   ```
6. Demo files are in `Documents\TRUGVOX-demo`: `call-freezer.wav` (call recording) and `staff-photo.png`.
7. Have the portal tokens ready (from `%USERPROFILE%\.trugvox\local-accounts.txt`): **agent** (Call Centre) and
   **storeops** (Department Portal).
8. Do not open **Evaluation Centre** during the pitch. It shows a different, in-sample baseline run, not Model 1.

## Part 1. Introduction (1 minute)

**Show:** the launcher page (three mode cards).

**Say:**
> Saffron Retail Group has 60 stores in five regions. Feedback arrives from four channels: online reviews, in-app
> comments, staff shift notes and call-centre calls. In 26 weeks that is 39,769 messages in English, Hinglish, Tamil
> and Marathi, full of typos and short forms. A broken freezer or a mislabelled allergen gets buried and surfaces
> weeks late.
>
> TRUGVOX is a Voice-of-Store engine. It reads every message, gives it an issue type, a severity and an actionable
> flag, routes it to the owning department, flags issues that are rising at one store before they spread, and writes
> a weekly brief per region.
>
> It runs in three modes. Two run fully offline on this laptop, no internet, no cloud. The third uses the cloud for
> speech-to-text and AI analysis.

## Part 2. Offline · Model 1, ZENITH rules (1.5 minutes)

**Say (while it loads):**
> Model 1 is our competition engine. It follows the RT-05 rules exactly and runs on a laptop CPU with no internet.

**Do 1, live complaint (30 s).** Call Centre tab. Paste the **agent** token, store **ST-DK8JZ**, transcript:
```
Agent: Saffron Retail, how can I help? Customer: The paneer I bought yesterday was 4 days past expiry and my son had a stomach ache. Also the billing counter charged me twice for the same rice bag.
```
Submit. In the dashboard open **Severity & escalations** (or the record in **Internal feedback**).

**Say:**
> Expired product is IT16, owned by Store Ops. The child got ill, so by the annotation rule it is **critical**, and
> it is escalated. The double charge is a second problem in the same call, and it goes to its own department.

**Do 2, live emerging-issue run (30 s).** In PowerShell:
```
& "$HOME\Documents\TRUGVOX\.venv\Scripts\python.exe" FULL_CODE\detect.py --feedback "$HOME\.trugvox\organizer\rt05-39bdaa32c5b3\pack\R5_Voice_of_Store_Engine\data\feedback.csv" --as-of 2026-05-11 --out "$HOME\Documents\TRUGVOX-demo\week.csv"
```
It finishes in about 15 seconds. Show the first row: **IT17 (foreign object) at ST-D69EG, Saffron Market Kankarbagh**,
with five evidence IDs.

**Say:**
> This is the exact command format the jury runs. It only uses feedback up to that Sunday. It flagged the
> contamination at Kankarbagh in the week of 11 May, one week before the naive detector, with evidence from that store
> and that week.

**Say the measured results:**
> Measured honestly, out-of-fold with the official formula: classification **0.954**, primary score **0.772**,
> against **0.481** for the organisers' baseline. Of the records it escalates, **97.0%** are truly actionable, and
> **97.9%** of its high and critical escalations.

## Part 3. Offline · Model 2, all Indian languages (1.5 minutes)

**Do.** Dashboard top right: **Switch mode**, then **Open** on **Offline · Model 2**. It is ready in about 6 seconds.
Unlock again with the operator token if it asks.

**Say (while it loads):**
> RT-05 data is four languages in English letters. Real India is wider. Model 2 reads Telugu, Tamil, Kannada,
> Malayalam, Tulu, Hindi, Marathi, Bengali and more, in English letters or in their own script. Still offline.

**Do 1, one message with three problems (45 s).** Online review tab. Store **ST-BLYKN**, rating 1, text:
```
POTATOES KULLIPOINAI, MILK PALGIPOINAI, AC WORK CHESTHALE , security guard was very rude to my mother
```
Submit. Open the record (dashboard, **Online reviews**) and show **Other problems in this feedback**.

**Say:**
> One customer, four complaints in Telugu and English. Rotten potatoes and spoiled milk go to Supply Chain, the
> broken AC to Store Ops, the rude guard to HR. Each one quotes the customer's exact words as evidence.

**Do 2, the department view (30 s).** Department Portal tab. Paste the **storeops** token, **Open queue**, open the AC
complaint, type a note such as `Technician booked for tomorrow`, **Save follow-up**.

**Say:**
> Each department sees only its own work. Every action is audited, and HR cases stay restricted.

**Say the measured results:**
> Classification **0.954** in 5-fold cross-validation, and **0.938** issue-type accuracy on native-script South
> Indian messages in a test set we kept out of tuning.

## Part 4. Online (1 minute)

**Do.** **Switch mode**, then **Open** on **Online (API)**. Unlock again if it asks.

**Say:**
> Online mode adds the cloud. A call recording is turned into text by Groq, analysed by NVIDIA Kimi, with a free
> OpenRouter model as backup. Results are saved to Supabase, and the original audio and photos to Google Drive and
> Sheets.

**Do (pick one):**
* **Live:** Call Centre tab, sign in with the call-centre account email and password (type them yourself), store
  **ST-DK8JZ**, attach `Documents\TRUGVOX-demo\call-freezer.wav`, submit. After about 30 seconds open
  **Cloud results**: freezer failure, IT10, high, Store Ops, with the sentence from the call as evidence.
* **Safe (if the internet is slow):** open **Evidence Centre** and play the call already processed today, then
  **Cloud results** to show it in Supabase.

**Close (10 s):**
> Every message, in any channel and any Indian language, becomes a routed, evidence-backed action. Offline when you
> need it, cloud when you have it. That is TRUGVOX.

## If something goes wrong

* **Dashboard is blank after switching mode:** reload the page and unlock again.
* **Model 1 takes about 30 s to start.** Switch while you are talking.
* **Offline mode refuses audio.** That is by design: there is no speech recognition offline.
* **HR in the cloud:** a complaint whose main problem is HR is not uploaded to Supabase (privacy). For Part 4, use a
  non-HR example such as the freezer call.
* **Offline wording:** say "security guard was very rude". Offline models do not understand "security rash ga undi";
  online mode does.
