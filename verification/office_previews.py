"""Opt-in local rendering check. Requires Microsoft Office and pywin32 on Windows."""
import os
from pathlib import Path
import unittest
from browser_rendering import BrowserRendering, config, expect
from office_samples import samples


class OfficeCheck(BrowserRendering):
    def test_local_office(self):
        page = self.page
        page.set_viewport_size({"width": 1540, "height": 925})
        page.emulate_media(reduced_motion="reduce")
        page.evaluate("setSidebarCollapsed(true)")
        for ext, original in samples():
            name = "Preview." + ext
            path = config.OUTPUT_DIR / name
            path.write_bytes(original)
            print("Opening", ext, flush=True)
            page.evaluate("name => openFilePreview(null, name.split('.').pop(), name)", name)
            panel = page.locator("#previewModal")
            expect(panel.locator(".office-canvas")).to_be_visible(timeout=70000)
            expect(panel.locator(".office-page.loaded").first).to_be_visible(timeout=16000)
            self.assertEqual(path.read_bytes(),original)
            render = page.request.get(self.host + "/api/preview/" + name).json()
            self.assertEqual(render["view_type"],"office")
            self.assertTrue(render["raster"])
            self.assertEqual(len(render["parts"]), 2 if ext=="xlsx" else 1)
            self.assertEqual(render["parts"][0]["pages"], 3 if ext=="pptx" else 1)
            expected = "/api/office-preview/" + render["render_id"]
            self.assertEqual(panel.locator(".office-page img").first.get_attribute("src"),expected + "/0/1")
            if ext=="pptx":
                panel.get_by_role("button",name="Next slide").click()
                expect(panel.locator(".office-tools input")).to_have_value("2")
                expect(panel.locator('.office-page[data-number="2"].loaded')).to_be_in_viewport()
            if ext=="xlsx":
                panel.get_by_role("button",name="Materials").click()
                expect(panel.locator(".office-page.loaded img").first).to_have_attribute("src",expected+"/1/1")
                panel.get_by_role("button",name="Reservations").click()
                expect(panel.locator(".office-page.loaded img").first).to_have_attribute("src",expected+"/0/1")
                expect(panel.get_by_role("button",name="Fit to width")).not_to_have_text("100%")
                if os.getenv("OPENCHAT_CHECK_SCREENSHOTS") == "1":
                    panel.screenshot(path=Path(__file__).parent / "office-check" / "sheet.png")
                panel.get_by_role("button",name="Fit to width").click()
            before = panel.locator(".office-page").first.bounding_box()["width"]
            panel.get_by_role("button",name="Zoom in").click()
            page.wait_for_function("w => document.querySelector('.office-page').clientWidth > w*1.23", arg=before)
            after = panel.locator(".office-page").first.bounding_box()["width"]
            self.assertAlmostEqual(after / before,1.25,delta=.02)
            panel.get_by_role("button",name="Fit to width").click()
            page.wait_for_function("w => Math.abs(document.querySelector('.office-page').clientWidth-w) <= 1", arg=before)
            if os.getenv("OPENCHAT_CHECK_SCREENSHOTS") == "1":
                folder = Path(__file__).parent / "office-check"
                folder.mkdir(exist_ok=True)
                panel.screenshot(path=folder/(ext+".png"))
            panel.locator("#closeModalBtn").click()
            expect(panel.locator(".office-viewer")).to_have_count(0)
            self.assertEqual(path.read_bytes(),original)
            self.assertFalse(list(config.OUTPUT_DIR.glob(".preview-*")))
            print(ext, "verified", flush=True)


if __name__ == "__main__":
    result = unittest.TextTestRunner().run(unittest.TestSuite([OfficeCheck("test_local_office")]))
    raise SystemExit(0 if result.wasSuccessful() else 1)
