"""
URL Article Extractor for Narrative Signal Engine
Fetches article title, source media, and body text from news URLs cleanly with SSL fallback.
"""
import re
import ssl
import urllib.request
import urllib.parse
from bs4 import BeautifulSoup
from typing import Dict, Any

class ArticleURLFetcher:
    def __init__(self):
        self.headers = {
            "User-Agent": "Mozilla/5.0 (Macintosh; Intel Mac OS X 10_15_7) AppleWebKit/537.36 (KHTML, like Gecko) Chrome/120.0.0.0 Safari/537.36",
            "Accept": "text/html,application/xhtml+xml,application/xml;q=0.9,*/*;q=0.8",
            "Accept-Language": "ko-KR,ko;q=0.9,en-US;q=0.8,en;q=0.7"
        }
        # SSL context fallback to prevent Mac SSL certificate errors
        try:
            self.ssl_context = ssl._create_unverified_context()
        except Exception:
            self.ssl_context = None

    def fetch_article(self, url: str) -> Dict[str, Any]:
        url = url.strip()
        # Clean quotes or stray characters
        url = url.replace('"', '').replace("'", "")
        
        if not url.startswith("http://") and not url.startswith("https://"):
            url = "https://" + url

        parsed_url = urllib.parse.urlparse(url)
        domain = parsed_url.netloc

        try:
            req = urllib.request.Request(url, headers=self.headers)
            kwargs = {"timeout": 10}
            if self.ssl_context:
                kwargs["context"] = self.ssl_context

            with urllib.request.urlopen(req, **kwargs) as response:
                content_type = response.headers.get_content_charset() or "utf-8"
                html_bytes = response.read()
                
            try:
                html = html_bytes.decode(content_type, errors="ignore")
            except Exception:
                html = html_bytes.decode("euc-kr", errors="ignore")

            soup = BeautifulSoup(html, "html.parser")

            # Decompose unwanted elements
            for tag in soup(["script", "style", "nav", "footer", "header", "aside", "iframe", "button", "figcaption"]):
                tag.decompose()

            # 1. Extract Title
            title = ""
            og_title = soup.find("meta", property="og:title") or soup.find("meta", attrs={"name": "twitter:title"})
            if og_title and og_title.get("content"):
                title = og_title["content"].strip()
            elif soup.title and soup.title.string:
                title = soup.title.string.strip()

            # Clean up common title suffixes
            title = re.sub(r"\s*[-|::]\s*(네이버 뉴스|연합뉴스|한국경제|매일경제|조선일보|중앙일보|동아일보|CNBC|Bloomberg|Reuters).*", "", title, flags=re.IGNORECASE)

            # 2. Extract Source
            source = ""
            og_source = soup.find("meta", property="og:site_name")
            if og_source and og_source.get("content"):
                source = og_source["content"].strip()
            else:
                if "naver.com" in domain: source = "네이버 뉴스"
                elif "daum.net" in domain or "kakao.com" in domain: source = "다음 뉴스"
                elif "hankyung.com" in domain: source = "한국경제"
                elif "mk.co.kr" in domain: source = "매일경제"
                elif "chosun.com" in domain: source = "조선일보"
                elif "bloomberg.com" in domain: source = "Bloomberg"
                elif "cnbc.com" in domain: source = "CNBC"
                elif "reuters.com" in domain: source = "Reuters"
                else: source = domain.replace("www.", "")

            # 3. Extract Main Body Content
            content = ""
            body_container = (
                soup.find("div", id="dic_area") or # Naver News main article body
                soup.find("div", id="newsct_article") or
                soup.find("section", class_=re.compile(r"article[_-]?body", re.I)) or
                soup.find("div", id="articleBody") or
                soup.find("div", class_=re.compile(r"article[_-]?body|news[_-]?body|content_text", re.I)) or
                soup.find("article")
            )

            if body_container:
                raw_paragraphs = [p.get_text().strip() for p in body_container.find_all(["p", "div"]) if len(p.get_text().strip()) > 15]
            else:
                raw_paragraphs = [p.get_text().strip() for p in soup.find_all("p") if len(p.get_text().strip()) > 15]

            # Filter noise (boilerplate, copyright, subscription lines)
            clean_paragraphs = []
            for p in raw_paragraphs:
                if any(noise in p for noise in ["구독하고 메인에서", "댓글 정책", "Copyright", "무단 전재", "AI 학습 및 활용 금지", "이 기사를 본 이용자"]):
                    continue
                clean_paragraphs.append(p)

            content = "\n\n".join(clean_paragraphs[:20])

            if not content or len(content) < 30:
                content = soup.get_text()
                # Clean multiple blank lines
                content = re.sub(r"\n\s*\n", "\n\n", content)[:1500]

            return {
                "title": title or "기사 제목",
                "source": source or domain,
                "content": content.strip(),
                "url": url
            }

        except Exception as e:
            return {
                "title": "",
                "source": domain,
                "content": "",
                "error": f"기사 URL 접근 오류 ({type(e).__name__}): {str(e)}",
                "url": url
            }
