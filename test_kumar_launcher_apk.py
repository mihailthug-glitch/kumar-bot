import os
import unittest

HERE = os.path.dirname(os.path.abspath(__file__))


def read(name):
    with open(os.path.join(HERE, name), encoding="utf-8") as fh:
        return fh.read()


class LauncherApkTests(unittest.TestCase):
    def setUp(self):
        self.html = read("kumar_app.html")

    def test_social_card_opens_latest_apk_instead_of_the_social_screen(self):
        self.assertIn('data-apk-open="1"', self.html)
        self.assertIn("location.origin+'/latest-apk'", self.html)
        self.assertIn("if(d.apkOpen){openLatestApk();return}", self.html)
        self.assertIn("[data-donate-open],[data-apk-open]", self.html)    # клик по карточке подхватывается общим обработчиком
        self.assertNotIn("data-ks-entry", self.html)

    def test_social_screens_are_gone(self):
        for needle in ("viewKumarSocial", "KUMAR SOCIAL:", "Kumar Social · дизайн", "ksRenderHook",
                       "['social','🌐','Соцсеть']", "data-ks="):
            self.assertNotIn(needle, self.html, needle)

    def test_latest_apk_route_still_exists(self):
        web = read("kumar_webapp.py")
        self.assertIn('app.router.add_get("/latest-apk", latest_apk)', web)


if __name__ == "__main__":
    unittest.main()
