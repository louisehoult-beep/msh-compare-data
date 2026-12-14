# Store screenshots (made 07/11/2026)

Folders: `app-store-iphone-6.7/` (1290x2796) and `google-play-phone/` (1080x2340). Five screens each: 01-welcome, 02-events, 03-jobs, 04-community, 05-profile-privacy.

## How
`make_screenshots.mjs` copies `client/src` (unchanged) to a work folder, adds an in-page `fetch` stub (`stub.js`, screenshots only, never in the app), builds with Vite and captures with headless Chrome (puppeteer-core, device scale factor 3: 430x932 for iPhone, 360x780 for Android). The app's own React code and styles.css render the screens. Run: `WORK=<folder with npm i vite@5 @vitejs/plugin-react@4 react@18 react-dom@18 puppeteer-core@23> node make_screenshots.mjs`. Hero photos load from the live Hub site, so it needs internet.

## Data
- Events: `supabase/migrations/20261026180000_industry_nurses_app.sql` seed, which matches https://medsalesintelligencehub.co.uk/association-conferences/ (re-read 07/11/2026). Events already past on 07/11/2026 are left out.
- Jobs (4): the Hub careers feed `data/supplier-careers.json` (generated 03/11/2026, read from each employer's own Workday board): Smith+Nephew, Haemonetics, Globus Medical UK Ltd, Elekta. Titles, locations and links in `jobs-source.json`. Employer pages returned HTTP 200 on 07/11/2026 (Workday returns 200 for every page, so this does not prove a role is still open). Only a small excerpt is used; the file's terms restrict bulk reuse.
- Community: channel titles and descriptions from the same migration. No posts. The "N threads" line is hidden by screenshot-only CSS because the stub has no real counts.
- Profile: a placeholder member ("Association Member", Clinical specialist, Medical device company) with the directory opt-in left at its default (off). No real person, no email shown.
- Welcome: signed-out landing page, no data.
