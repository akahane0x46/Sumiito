// Regenerate the Windows executable icon from the actual widget after a frontend build.
import { chromium } from 'playwright-core'
import { writeFile } from 'node:fs/promises'

const browser = await chromium.launch(process.env.CHROME_PATH ? {executablePath:process.env.CHROME_PATH} : {channel:'chrome'})
try {
  const page = await browser.newPage()
  await page.goto(new URL('../../sumiito/static/index.html#widget&alpha=0',import.meta.url).href)
  await page.locator('.widget .mark').waitFor()
  const sizes = [16, 24, 32, 48, 64, 128, 256]
  const entries = Buffer.alloc(6 + 16 * sizes.length)
  entries.writeUInt16LE(1, 2)
  entries.writeUInt16LE(sizes.length, 4)
  const pngs = []
  let offset = entries.length
  for (const [i, size] of sizes.entries()) {
    await page.setViewportSize({width:size,height:size})
    const img = await page.screenshot({omitBackground:true})
    const start = 6 + i * 16
    entries[start] = entries[start+1] = size % 256
    entries.writeUInt16LE(1, start+4)
    entries.writeUInt16LE(32, start+6)
    entries.writeUInt32LE(img.length, start+8)
    entries.writeUInt32LE(offset, start+12)
    offset += img.length
    pngs.push(img)
  }
  await writeFile(new URL('../sumiito.ico',import.meta.url),Buffer.concat([entries,...pngs]))
} finally {
  await browser.close()
}
