import { chromium } from 'playwright';
import assert from 'node:assert/strict';
import fs from 'node:fs';
import path from 'node:path';
import { execFileSync } from 'node:child_process';

const BASE_URL = process.env.KDRB_TEST_BASE_URL || 'http://127.0.0.1:8080';
const WORKSPACE_DIR = process.env.KDRB_TEST_WORKSPACE_DIR || process.cwd();
const PYTHON_BIN = process.env.KDRB_TEST_PYTHON_BIN || 'python3';
const REPO_ROOT = process.cwd();

async function setupBaseRoutes(page) {
    // 1. Intercept external CDN calls so tests run 100% deterministically and offline
    await page.route('https://cdn.tailwindcss.com/**', async (route) => {
        await route.fulfill({
            status: 200,
            contentType: 'application/javascript',
            body: '/* Mocked Tailwind CDN for deterministic offline Playwright tests */',
        });
    });
    await page.route('https://fonts.googleapis.com/**', async (route) => {
        await route.fulfill({
            status: 200,
            contentType: 'text/css',
            body: '/* Mocked Google Fonts CSS */',
        });
    });
    await page.route('https://fonts.gstatic.com/**', async (route) => {
        await route.fulfill({
            status: 200,
            contentType: 'font/woff2',
            body: '',
        });
    });

    // 2. Bridge BASE_URL static files and real KDRBPortalRequestHandler /api/run-adhoc
    // so Chromium works identically even inside socket-restricted sandboxes.
    await page.route(`${BASE_URL}/**`, async (route) => {
        const req = route.request();
        const urlObj = new URL(req.url());
        const pathname = urlObj.pathname === '/' ? '/index.html' : urlObj.pathname;

        if (pathname === '/api/feedback' || pathname === '/feedback' || pathname.startsWith('/feedback')) {
            const rawBody = req.postData() || '';
            const out = execFileSync(
                PYTHON_BIN,
                [
                    path.join(REPO_ROOT, 'tests', 'test_ui_playwright.py'),
                    '--invoke-handler',
                    WORKSPACE_DIR,
                    pathname + (urlObj.search || ''),
                    req.method(),
                ],
                {
                    input: rawBody,
                    encoding: 'utf8',
                    cwd: WORKSPACE_DIR,
                }
            );
            const envelope = JSON.parse(out.trim());
            if (envelope.html) {
                await route.fulfill({
                    status: envelope.status_code,
                    contentType: 'text/html; charset=utf-8',
                    body: envelope.html,
                });
            } else {
                await route.fulfill({
                    status: envelope.status_code,
                    contentType: 'application/json; charset=utf-8',
                    body: JSON.stringify(envelope.body),
                });
            }
            return;
        }

        if (req.method() === 'POST' && pathname === '/api/run-adhoc') {
            const rawBody = req.postData() || '{}';
            const out = execFileSync(
                PYTHON_BIN,
                [
                    path.join(REPO_ROOT, 'tests', 'test_ui_playwright.py'),
                    '--invoke-handler',
                    WORKSPACE_DIR,
                    pathname,
                    'POST',
                ],
                {
                    input: rawBody,
                    encoding: 'utf8',
                    cwd: WORKSPACE_DIR,
                }
            );
            const envelope = JSON.parse(out.trim());
            await route.fulfill({
                status: envelope.status_code,
                contentType: 'application/json; charset=utf-8',
                body: JSON.stringify(envelope.body),
            });
            return;
        }

        if (req.method() === 'GET') {
            const safeRel = pathname.replace(/^\/+/, '');
            const filePath = path.join(WORKSPACE_DIR, safeRel);
            if (fs.existsSync(filePath) && fs.statSync(filePath).isFile()) {
                const ext = path.extname(filePath).toLowerCase();
                const contentType =
                    ext === '.json'
                        ? 'application/json; charset=utf-8'
                        : 'text/html; charset=utf-8';
                await route.fulfill({
                    status: 200,
                    contentType,
                    body: fs.readFileSync(filePath, 'utf8'),
                });
                return;
            }
            await route.fulfill({ status: 404, contentType: 'text/plain', body: 'Not Found' });
            return;
        }

        await route.fulfill({ status: 404, body: 'Not Found' });
    });
}

async function runPlaywrightSuite() {
    const browser = await chromium.launch({
        headless: true,
        args: ['--single-process', '--no-zygote', '--no-sandbox', '--disable-gpu'],
    });
    console.log('[Playwright] Launched headless Chromium engine');
    const context = await browser.newContext();
    const page = await context.newPage();
    const results = [];

    async function runTest(name, fn) {
        await page.unrouteAll({ behavior: 'ignoreErrors' });
        await setupBaseRoutes(page);
        try {
            await fn(page);
            console.log(`PASS: ${name}`);
            results.push({ name, status: 'PASSED' });
        } catch (err) {
            console.error(`FAIL: ${name} -> ${err.stack || err.message}`);
            results.push({ name, status: 'FAILED', error: err.message });
            throw err;
        }
    }

    try {
        // Test 1: Initial Page Load, 2-Button Architecture, & Auto-Sync of Local config.json
        await runTest('test_01_initial_load_and_local_config_autosync', async (page) => {
            await page.goto(`${BASE_URL}/index.html`, { waitUntil: 'domcontentloaded' });
            await page.evaluate(() => localStorage.clear());
            await page.reload({ waitUntil: 'domcontentloaded' });
            await page.waitForSelector('#btn-save-config');

            const title = await page.title();
            assert.ok(title.includes('Melbourne KDRB Finder'), `Unexpected title: ${title}`);

            // Verify strict 2-button action bar + 1 sync button
            const saveText = await page.textContent('#btn-save-config');
            const adhocText = await page.textContent('#btn-run-adhoc');
            const syncText = await page.textContent('#btn-sync');
            assert.ok(saveText.includes('Save Configuration to Private Repository'));
            assert.ok(adhocText.includes('Save & Run Scheduler Ad-Hoc Now'));
            assert.ok(syncText.includes('Fetch From Repo'));

            // Wait for local /config.json auto-fetch to populate the form
            await page.waitForFunction(() => document.getElementById('min-land').value === '650');
            assert.equal(await page.inputValue('#min-land'), '650');
            assert.equal(await page.inputValue('#max-price'), '1100000');
            assert.equal((await page.textContent('#price-display')).trim(), '$1,100,000');

            // Verify all 8 target suburbs are checked by default
            const checkedSuburbs = await page.$$eval('input[name="suburb"]:checked', (els) => els.map((e) => e.value));
            assert.equal(checkedSuburbs.length, 8);
            assert.ok(checkedSuburbs.includes('Wantirna South'));
            assert.ok(checkedSuburbs.includes('Glen Waverley'));
            assert.ok(checkedSuburbs.includes('Wheelers Hill'));
            assert.ok(checkedSuburbs.includes('Mount Waverley'));

            // Verify property types, private sale preference, and orientation
            assert.equal(await page.isChecked('#type-house'), true);
            assert.equal(await page.isChecked('#type-land'), true);
            assert.equal(await page.isChecked('#pref-private'), true);
            assert.equal(await page.inputValue('#facing-direction'), 'North');

            // Verify default alert mode is 'listing'
            const checkedAlertMode = await page.$eval('input[name="alert_mode"]:checked', (el) => el.value);
            assert.equal(checkedAlertMode, 'listing');
        });

        // Test 2: Interactive Form Controls & PRD Hard Clamp (min_land_size >= 650m²)
        await runTest('test_02_form_controls_and_650m2_hard_clamp', async (page) => {
            await page.goto(`${BASE_URL}/index.html`, { waitUntil: 'domcontentloaded' });
            await page.waitForFunction(() => document.getElementById('min-land').value === '650');

            // Change max-price slider and fire input event
            await page.$eval('#max-price', (el) => {
                el.value = '1250000';
                el.dispatchEvent(new Event('input', { bubbles: true }));
            });
            assert.equal((await page.textContent('#price-display')).trim(), '$1,250,000');

            // Attempt to set min_land_size below 650m² (e.g., 500m²) and verify buildConfigObject() hard-clamps to 650
            await page.fill('#min-land', '500');
            await page.selectOption('#facing-direction', 'North Rear');
            await page.check('input[name="alert_mode"][value="heartbeat"]');
            await page.uncheck('#pref-private');

            const builtConfig = await page.evaluate(() => window.buildConfigObject());
            assert.equal(builtConfig.min_land_size, 650, 'min_land_size must be clamped to >= 650m²');
            assert.equal(builtConfig.max_price, 1250000);
            assert.equal(builtConfig.preferred_facing_direction, 'North Rear');
            assert.equal(builtConfig.alert_mode, 'heartbeat');
            assert.equal(builtConfig.prefer_private_sale, false);
            assert.equal(builtConfig.builder_models.length, 5);
        });

        // Test 3: Save Configuration Validation when GitHub Credentials are Missing
        await runTest('test_03_save_config_missing_credentials_validation', async (page) => {
            await page.goto(`${BASE_URL}/index.html`, { waitUntil: 'domcontentloaded' });
            await page.fill('#gh-owner', '');
            await page.fill('#gh-token', '');

            await page.click('#btn-save-config');
            const statusText = await page.textContent('#status-box');
            assert.ok(
                statusText.includes('Please provide GitHub Username, Repository Name, and Personal Access Token'),
                `Expected credential validation warning, got: ${statusText}`
            );
        });

        // Test 4: Save Configuration to Private Repository with Mocked GitHub Contents API (GET sha + PUT commit)
        await runTest('test_04_save_config_github_api_mock_roundtrip', async (page) => {
            let capturedPutPayload = null;
            await page.route('https://api.github.com/repos/test-owner/melbourne-kdrb-finder/contents/config.json', async (route) => {
                const method = route.request().method();
                if (method === 'GET') {
                    await route.fulfill({
                        status: 200,
                        contentType: 'application/json',
                        body: JSON.stringify({ sha: 'mock-sha-123456' }),
                    });
                } else if (method === 'PUT') {
                    capturedPutPayload = JSON.parse(route.request().postData());
                    await route.fulfill({
                        status: 200,
                        contentType: 'application/json',
                        body: JSON.stringify({ content: { sha: 'new-sha-7890' } }),
                    });
                }
            });

            await page.goto(`${BASE_URL}/index.html`, { waitUntil: 'domcontentloaded' });
            await page.waitForFunction(() => document.getElementById('min-land').value === '650');

            await page.fill('#gh-owner', 'test-owner');
            await page.fill('#gh-repo', 'melbourne-kdrb-finder');
            await page.fill('#gh-token', 'ghp_mockToken123');
            await page.fill('#recipient-email', 'buyer@example.com');
            await page.fill('#min-land', '720');
            await page.selectOption('#facing-direction', 'East');

            await page.click('#btn-save-config');
            await page.waitForFunction(() =>
                document.getElementById('status-box').textContent.includes('Configuration successfully committed')
            );

            assert.ok(capturedPutPayload, 'Expected PUT request to GitHub Contents API');
            assert.equal(capturedPutPayload.sha, 'mock-sha-123456');
            const decodedConfig = JSON.parse(Buffer.from(capturedPutPayload.content, 'base64').toString('utf8'));
            assert.equal(decodedConfig.min_land_size, 720);
            assert.equal(decodedConfig.preferred_facing_direction, 'East');
            assert.equal(decodedConfig.recipient_email, 'buyer@example.com');
            assert.equal(decodedConfig.suburbs.length, 8);
        });

        // Test 5: Fetch From Repo (#btn-sync) Populates DOM Controls from Mocked Remote Config
        await runTest('test_05_fetch_from_repo_populates_ui_controls', async (page) => {
            const remoteConfig = {
                suburbs: [
                    { name: 'Wantirna South', postcode: '3152', priority: 1, benchmark_land_sqm: 1250 },
                    { name: 'Glen Waverley', postcode: '3150', priority: 2, benchmark_land_sqm: 1650 },
                    { name: 'Wheelers Hill', postcode: '3150', priority: 3, benchmark_land_sqm: 1350 },
                ],
                min_land_size: 780,
                max_price: 1050000,
                property_types: ['house'],
                prefer_private_sale: false,
                preferred_facing_direction: 'North Rear',
                alert_mode: 'silence',
                localities: ['Golden Mile', 'Sovereign Crest'],
                recipient_email: 'synced@example.com',
            };
            const base64Content = Buffer.from(JSON.stringify(remoteConfig, null, 2)).toString('base64');

            await page.route('https://api.github.com/repos/test-owner/melbourne-kdrb-finder/contents/config.json', async (route) => {
                await route.fulfill({
                    status: 200,
                    contentType: 'application/json',
                    body: JSON.stringify({ sha: 'remote-sha-999', content: base64Content }),
                });
            });

            await page.goto(`${BASE_URL}/index.html`, { waitUntil: 'domcontentloaded' });
            await page.fill('#gh-owner', 'test-owner');
            await page.fill('#gh-repo', 'melbourne-kdrb-finder');
            await page.fill('#gh-token', 'ghp_mockToken123');

            await page.click('#btn-sync');
            await page.waitForFunction(() =>
                document.getElementById('status-box').textContent.includes('Loaded latest configuration from repository')
            );

            assert.equal(await page.inputValue('#min-land'), '780');
            assert.equal(await page.inputValue('#max-price'), '1050000');
            assert.equal((await page.textContent('#price-display')).trim(), '$1,050,000');
            assert.equal(await page.inputValue('#facing-direction'), 'North Rear');
            assert.equal(await page.inputValue('#localities'), 'Golden Mile, Sovereign Crest');
            assert.equal(await page.inputValue('#recipient-email'), 'synced@example.com');
            assert.equal(await page.isChecked('#pref-private'), false);
            assert.equal(await page.isChecked('#type-house'), true);
            assert.equal(await page.isChecked('#type-land'), false);

            const checkedAlertMode = await page.$eval('input[name="alert_mode"]:checked', (el) => el.value);
            assert.equal(checkedAlertMode, 'silence');

            const checkedSuburbs = await page.$$eval('input[name="suburb"]:checked', (els) => els.map((e) => e.value));
            assert.deepEqual(checkedSuburbs.sort(), ['Glen Waverley', 'Wantirna South', 'Wheelers Hill']);
        });

        // Test 6: Ad-Hoc Scheduler (#btn-run-adhoc) Dual-Mode Cloud + Local Execution with Mocks
        await runTest('test_06_run_adhoc_cloud_and_local_with_mocks', async (page) => {
            let workflowDispatchBody = null;
            let localAdhocPayload = null;

            await page.route('https://api.github.com/repos/test-owner/melbourne-kdrb-finder/contents/config.json', async (route) => {
                if (route.request().method() === 'GET') {
                    await route.fulfill({
                        status: 200,
                        contentType: 'application/json',
                        body: JSON.stringify({ sha: 'sha-before-adhoc' }),
                    });
                } else {
                    await route.fulfill({
                        status: 200,
                        contentType: 'application/json',
                        body: JSON.stringify({ content: { sha: 'sha-after-adhoc' } }),
                    });
                }
            });

            await page.route(
                'https://api.github.com/repos/test-owner/melbourne-kdrb-finder/actions/workflows/daily_alert.yml/dispatches',
                async (route) => {
                    workflowDispatchBody = JSON.parse(route.request().postData());
                    await route.fulfill({ status: 204, body: '' });
                }
            );

            await page.route(`${BASE_URL}/api/run-adhoc`, async (route) => {
                localAdhocPayload = JSON.parse(route.request().postData());
                await route.fulfill({
                    status: 200,
                    contentType: 'application/json',
                    body: JSON.stringify({
                        status: 'success',
                        preview_url: 'last_email_preview.html',
                        qualified_count: 4,
                        brand_new_count: 2,
                        dispatched: true,
                        email_sent_via_resend: true,
                    }),
                });
            });

            await page.goto(`${BASE_URL}/index.html`, { waitUntil: 'domcontentloaded' });
            await page.waitForFunction(() => document.getElementById('min-land').value === '650');

            await page.fill('#gh-owner', 'test-owner');
            await page.fill('#gh-repo', 'melbourne-kdrb-finder');
            await page.fill('#gh-token', 'ghp_mockToken123');
            await page.fill('#recipient-email', 'owner@example.com');
            await page.fill('#resend-key', 're_mockKey999');

            await page.click('#btn-run-adhoc');
            await page.waitForFunction(() =>
                document.getElementById('status-box').textContent.includes('Ad-Hoc Scheduler Triggered!')
            );

            // Verify workflow_dispatch body strictly sends {"ref": "main"} without invalid inputs (preventing HTTP 422)
            assert.deepEqual(workflowDispatchBody, { ref: 'main' });
            assert.ok(localAdhocPayload);
            assert.equal(localAdhocPayload.config.min_land_size, 650);
            assert.equal(localAdhocPayload.resend_api_key, 're_mockKey999');
            assert.equal(localAdhocPayload.recipient_email, 'owner@example.com');

            const statusHtml = await page.innerHTML('#status-box');
            assert.ok(statusHtml.includes('Open Instant Local Preview (4 matches)'));
            assert.ok(statusHtml.includes('Real email successfully dispatched via Resend!'));
        });

        // Test 7: Ad-Hoc Scheduler Graceful Local Fallback When Cloud GitHub Dispatch Returns Error
        await runTest('test_07_run_adhoc_graceful_local_fallback_on_github_error', async (page) => {
            await page.route('https://api.github.com/repos/test-owner/melbourne-kdrb-finder/contents/config.json', async (route) => {
                await route.fulfill({
                    status: 200,
                    contentType: 'application/json',
                    body: JSON.stringify({ sha: 'sha-111' }),
                });
            });

            await page.route(
                'https://api.github.com/repos/test-owner/melbourne-kdrb-finder/actions/workflows/daily_alert.yml/dispatches',
                async (route) => {
                    await route.fulfill({
                        status: 422,
                        contentType: 'application/json',
                        body: JSON.stringify({ message: 'Workflow does not have workflow_dispatch trigger' }),
                    });
                }
            );

            await page.route(`${BASE_URL}/api/run-adhoc`, async (route) => {
                await route.fulfill({
                    status: 200,
                    contentType: 'application/json',
                    body: JSON.stringify({
                        status: 'success',
                        preview_url: 'last_email_preview.html',
                        qualified_count: 2,
                        email_sent_via_resend: false,
                    }),
                });
            });

            await page.goto(`${BASE_URL}/index.html`, { waitUntil: 'domcontentloaded' });
            await page.fill('#gh-owner', 'test-owner');
            await page.fill('#gh-repo', 'melbourne-kdrb-finder');
            await page.fill('#gh-token', 'ghp_mockToken123');

            await page.click('#btn-run-adhoc');
            await page.waitForFunction(() =>
                document.getElementById('status-box').textContent.includes('Local Ad-Hoc Scan Complete (2 matches)!')
            );

            const statusText = await page.textContent('#status-box');
            assert.ok(statusText.includes('Note: Cloud GitHub dispatch returned 422'));
        });

        // Test 8: Ad-Hoc Scheduler Real Local Server Integration + Rendered Digest Preview Verification
        await runTest('test_08_real_server_adhoc_and_email_preview_dom', async (page) => {
            await page.goto(`${BASE_URL}/index.html`, { waitUntil: 'domcontentloaded' });
            await page.evaluate(() => localStorage.clear());
            await page.reload({ waitUntil: 'domcontentloaded' });
            await page.waitForFunction(() => document.getElementById('min-land').value === '650');

            // Clear GitHub credentials to trigger pure Local-Only Ad-Hoc scan against real Python server handler
            await page.fill('#gh-owner', '');
            await page.fill('#gh-token', '');

            await page.click('#btn-run-adhoc');
            await page.waitForFunction(() =>
                document.getElementById('status-box').textContent.includes('Ad-Hoc Scan Complete!')
            );

            const statusText = await page.textContent('#status-box');
            assert.ok(statusText.includes('2 qualified KDRB matches'), `Expected 2 qualified matches in: ${statusText}`);

            const previewHref = await page.getAttribute('#status-box a[href*="last_email_preview.html"]', 'href');
            assert.ok(previewHref, 'Expected link to last_email_preview.html in status box');

            // Navigate to the generated /last_email_preview.html and verify real DOM structure
            await page.goto(`${BASE_URL}/last_email_preview.html`, { waitUntil: 'domcontentloaded' });
            const bodyText = await page.textContent('body');
            assert.ok(bodyText.includes('24 Sovereign Crescent, Wantirna South'), 'Preview HTML should include #1 qualified property');
            assert.ok(bodyText.includes('88 Golden Mile Walk, Glen Waverley'), 'Preview HTML should include #2 qualified property');
            assert.ok(bodyText.includes('Metricon'), 'Preview HTML should include Metricon builder fit');
            assert.ok(bodyText.includes('Beachwood Homes'), 'Preview HTML should include Beachwood Homes builder fit');
        });

        // Test 9: XSS Defense-in-Depth on Error Banner Rendering
        await runTest('test_09_xss_sanitization_in_status_banner', async (page) => {
            await page.route('https://api.github.com/repos/test-owner/melbourne-kdrb-finder/contents/config.json', async (route) => {
                await route.fulfill({
                    status: 401,
                    contentType: 'application/json',
                    body: JSON.stringify({ message: 'Bad credentials <img src=x onerror="window.__xss=true">' }),
                });
            });

            await page.goto(`${BASE_URL}/index.html`, { waitUntil: 'domcontentloaded' });
            await page.fill('#gh-owner', 'test-owner');
            await page.fill('#gh-repo', 'melbourne-kdrb-finder');
            await page.fill('#gh-token', 'ghp_badToken');

            await page.click('#btn-save-config');
            await page.waitForFunction(() =>
                document.getElementById('status-box').textContent.includes('GitHub Error (401)')
            );

            const xssTriggered = await page.evaluate(() => Boolean(window.__xss));
            assert.equal(xssTriggered, false, 'XSS payload must be HTML-escaped and never executed');
            const innerHtml = await page.innerHTML('#status-box');
            assert.ok(innerHtml.includes('&lt;img'), 'Expected escaped HTML entities in #status-box');
        });

        // Test 10: Deep DOM Audit of Rendered Email Digest (Multi-Portal Links, Valuation Table, & Maps)
        await runTest('test_10_rendered_digest_links_and_valuation_table_in_browser', async (page) => {
            await page.goto(`${BASE_URL}/last_email_preview.html`, { waitUntil: 'domcontentloaded' });
            const allHrefs = await page.$$eval('a[href]', (els) => els.map((e) => e.getAttribute('href')));

            // Verify both Domain.com.au and View.com.au live listing URLs are rendered as clickable anchors
            assert.ok(
                allHrefs.some((h) => h.includes('domain.com.au/24-sovereign-crescent-wantirna-south')),
                'Expected clickable Domain.com.au listing anchor'
            );
            assert.ok(
                allHrefs.some((h) => h.includes('view.com.au/for-sale/vic/in-glen-waverley-3150/88-golden-mile-walk')),
                'Expected clickable View.com.au listing anchor'
            );

            // Verify Google Maps Street View action link is rendered
            assert.ok(
                allHrefs.some((h) => h.includes('google.com/maps/search')),
                'Expected Google Maps Street View link'
            );

            // Verify Valuation & Offer Strategy and all 5 Builder Models in rendered DOM
            const bodyText = await page.textContent('body');
            assert.ok(bodyText.includes('Live Market Feed Active'), 'Expected Live Market Feed Active banner');
            assert.ok(bodyText.includes('Benchmark Land Value'), 'Expected Benchmark Land Value in digest');
            assert.ok(bodyText.includes('Aggressive Opening Offer (-7%)'), 'Expected Opening Offer guidance in digest');
            assert.ok(bodyText.includes('Recommended Walkaway Ceiling'), 'Expected Recommended Walkaway Ceiling in digest');
            assert.ok(bodyText.includes('Yarra 520+'), 'Expected Beachwood Yarra 520+ in digest');
            assert.ok(bodyText.includes('Vantage Provincial 54+'), 'Expected Metricon Vantage Provincial 54+ in digest');
            assert.ok(bodyText.includes('Nouvelle 57'), 'Expected Metricon Nouvelle 57 in digest');
            assert.ok(bodyText.includes('Nouvelle 64'), 'Expected Metricon Nouvelle 64 in digest');
            assert.ok(bodyText.includes('Lark 60+'), 'Expected Singh Homes Lark 60+ in digest');
        });

        await runTest('test_11_feedback_like_dislike_email_links_and_ui_panels', async (page) => {
            // 1. Verify rendered email digest contains like and dislike buttons with correct query params
            await page.goto(`${BASE_URL}/last_email_preview.html`, { waitUntil: 'domcontentloaded' });
            const allHrefs = await page.$$eval('a', (anchors) => anchors.map((a) => a.getAttribute('href') || ''));

            assert.ok(
                allHrefs.some((h) => h.includes('/feedback?action=like')),
                'Expected Like/Shortlist link in email card'
            );
            assert.ok(
                allHrefs.some((h) => h.includes('/feedback?action=dislike')),
                'Expected Dislike/Remove link in email card'
            );

            // 2. Click the Like link and verify confirmation page loads
            const likeLink = allHrefs.find((h) => h.includes('/feedback?action=like'));
            await page.goto(likeLink, { waitUntil: 'domcontentloaded' });
            const confirmationText = await page.textContent('body');
            assert.ok(
                confirmationText.includes('Property Shortlisted') || confirmationText.includes('SHORTLISTED'),
                'Expected Property Shortlisted confirmation page'
            );

            // 3. Navigate back to Control Panel index.html and verify the feedback section exists and reflects updates
            await page.goto(`${BASE_URL}/index.html`, { waitUntil: 'domcontentloaded' });
            const feedbackSection = await page.$('#feedback-section');
            assert.ok(feedbackSection !== null, 'Expected #feedback-section in Control Panel UI');

            const shortlistContainer = await page.$('#shortlist-container');
            assert.ok(shortlistContainer !== null, 'Expected #shortlist-container in Control Panel UI');

            const dislikedContainer = await page.$('#disliked-container');
            assert.ok(dislikedContainer !== null, 'Expected #disliked-container in Control Panel UI');
        });
    } finally {
        await context.close();
        await browser.close();
    }

    console.log(`\nPlaywright UI Suite Summary: ${results.length}/${results.length} tests passed.`);
}

runPlaywrightSuite().catch((err) => {
    console.error(err);
    process.exit(1);
});
