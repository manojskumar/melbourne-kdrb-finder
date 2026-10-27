#!/usr/bin/env node
/**
 * Browser-grade "Browse Like a User" HTML fetcher powered by Playwright.
 * Bypasses TLS (JA3/JA4) & HTTP/2 bot blocks (HTTP 403) by navigating with a real
 * browser engine, masking automation indicators, and returning hydrated HTML.
 */

import { chromium, firefox, webkit } from 'playwright';

const STEALTH_INIT_SCRIPT = `
(() => {
    Object.defineProperty(navigator, 'webdriver', { get: () => undefined });
    Object.defineProperty(navigator, 'languages', { get: () => ['en-AU', 'en-US', 'en'] });
    Object.defineProperty(navigator, 'plugins', { get: () => [1, 2, 3, 4, 5] });
    window.chrome = window.chrome || { runtime: {} };
})();
`;

function isChallengeOrBlockPage(status, html) {
    if (!html || html.length < 1500) {
        return true;
    }
    const hasRealPayload =
        html.includes('__NEXT_DATA__') ||
        html.includes('ssrData') ||
        html.includes('listingsMap') ||
        html.includes('tieredResults');
    if (hasRealPayload) {
        return false;
    }
    if (
        status === 403 ||
        status === 429 ||
        html.includes('sec-if-cpt-container') ||
        html.includes('cf-browser-verification') ||
        html.includes('Just a moment...') ||
        html.includes('Access Denied')
    ) {
        return true;
    }
    return false;
}

async function fetchWithPlaywright(url, timeoutMs = 15000) {
    const engines = [
        {
            name: 'google-chrome',
            type: chromium,
            launchOpts: {
                channel: 'chrome',
                headless: true,
                timeout: 6000,
                args: [
                    '--headless=new',
                    '--disable-blink-features=AutomationControlled',
                    '--no-sandbox',
                    '--disable-dev-shm-usage',
                ],
            },
            userAgent:
                'Mozilla/5.0 (Macintosh; Intel Mac OS X 10_15_7) AppleWebKit/537.36 (KHTML, like Gecko) Chrome/131.0.0.0 Safari/537.36',
        },
        {
            name: 'chromium-new-headless',
            type: chromium,
            launchOpts: {
                headless: true,
                timeout: 6000,
                args: [
                    '--headless=new',
                    '--disable-blink-features=AutomationControlled',
                    '--no-sandbox',
                    '--disable-dev-shm-usage',
                ],
            },
            userAgent:
                'Mozilla/5.0 (Macintosh; Intel Mac OS X 10_15_7) AppleWebKit/537.36 (KHTML, like Gecko) Chrome/131.0.0.0 Safari/537.36',
        },
        {
            name: 'firefox',
            type: firefox,
            launchOpts: { headless: true, timeout: 6000 },
            userAgent:
                'Mozilla/5.0 (Macintosh; Intel Mac OS X 10.15; rv:132.0) Gecko/20100101 Firefox/132.0',
        },
        {
            name: 'webkit',
            type: webkit,
            launchOpts: { headless: true, timeout: 6000 },
            userAgent:
                'Mozilla/5.0 (Macintosh; Intel Mac OS X 10_15_7) AppleWebKit/605.1.15 (KHTML, like Gecko) Version/18.1 Safari/605.1.15',
        },
    ];

    const errors = [];
    for (const eng of engines) {
        let browser = null;
        try {
            browser = await eng.type.launch(eng.launchOpts);
            const context = await browser.newContext({
                userAgent: eng.userAgent,
                locale: 'en-AU',
                timezoneId: 'Australia/Melbourne',
                viewport: { width: 1440, height: 900 },
                extraHTTPHeaders: {
                    'Accept-Language': 'en-AU,en;q=0.9',
                    'Upgrade-Insecure-Requests': '1',
                },
            });
            await context.addInitScript(STEALTH_INIT_SCRIPT);
            const page = await context.newPage();

            // Block heavy image/font binaries to keep real-browser navigation fast (<2-3s)
            await page.route('**/*.{png,jpg,jpeg,webp,gif,svg,woff,woff2,ttf,mp4}', (route) =>
                route.abort()
            );

            const response = await page.goto(url, {
                waitUntil: 'domcontentloaded',
                timeout: timeoutMs,
            });
            let status = response ? response.status() : 0;
            let html = await page.content();

            // If a challenge script is running, give it up to 2.5s to resolve to __NEXT_DATA__
            if (isChallengeOrBlockPage(status, html)) {
                try {
                    await page.waitForSelector('script#__NEXT_DATA__', { timeout: 2500 });
                    html = await page.content();
                    status = 200;
                } catch (_) {
                    // Selector did not appear within 2.5s
                }
            }

            await context.close();
            await browser.close();
            browser = null;

            if (!isChallengeOrBlockPage(status, html) && status >= 200 && status < 400) {
                return { status: 200, engine: eng.name, html };
            }
            errors.push(`${eng.name}: HTTP ${status} (challenged=${isChallengeOrBlockPage(status, html)}, len=${html.length})`);
        } catch (err) {
            errors.push(`${eng.name}: ${err.message.split('\n')[0]}`);
        } finally {
            if (browser) {
                try {
                    await browser.close();
                } catch (_) {}
            }
        }
    }

    return { status: 403, engine: 'none', html: '', errors };
}

const targetUrl = process.argv[2];
if (!targetUrl) {
    console.error('Usage: node src/browser_fetch.mjs <url>');
    process.exit(2);
}

fetchWithPlaywright(targetUrl)
    .then((result) => {
        process.stdout.write(JSON.stringify(result));
        process.exit(result.status >= 200 && result.status < 400 ? 0 : 1);
    })
    .catch((err) => {
        process.stdout.write(JSON.stringify({ status: 500, html: '', error: err.message }));
        process.exit(1);
    });
