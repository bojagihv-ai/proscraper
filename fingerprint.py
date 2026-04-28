"""
fingerprint.py  —  우선순위 7: 브라우저 지문 위장 강화
────────────────────────────────────────────────────────
Canvas fingerprint, WebGL, 화면 해상도, 폰트 등
헤드리스 브라우저 탐지에 사용되는 속성을 실제 브라우저처럼 위장한다.

Playwright 페이지에 주입하는 JavaScript 스니펫 모음.
"""

import random

# 실제 사용자 화면 해상도 분포 (StatCounter 2024 기준)
_RESOLUTIONS = [
    (1920, 1080),
    (1366, 768),
    (1536, 864),
    (1440, 900),
    (2560, 1440),
    (1280, 720),
]

# 실제 브라우저가 보고하는 GPU 렌더러 목록
_WEBGL_RENDERERS = [
    "ANGLE (NVIDIA GeForce RTX 3070 Direct3D11 vs_5_0 ps_5_0)",
    "ANGLE (Intel(R) UHD Graphics 620 Direct3D11 vs_5_0 ps_5_0)",
    "ANGLE (AMD Radeon RX 6600 XT Direct3D11 vs_5_0 ps_5_0)",
    "ANGLE (NVIDIA GeForce GTX 1660 SUPER Direct3D11 vs_5_0 ps_5_0)",
]

_WEBGL_VENDORS = [
    "Google Inc. (NVIDIA)",
    "Google Inc. (Intel)",
    "Google Inc. (AMD)",
]


def get_stealth_script() -> str:
    """
    Playwright page.add_init_script()에 주입할 JS 문자열을 생성한다.
    호출마다 다른 파라미터로 고유한 지문을 생성한다.
    """
    w, h = random.choice(_RESOLUTIONS)
    renderer = random.choice(_WEBGL_RENDERERS)
    vendor = random.choice(_WEBGL_VENDORS)
    # Canvas 노이즈: 픽셀값에 미세한 변조를 추가해 지문을 매번 다르게 만든다
    noise = random.uniform(0.00001, 0.0001)
    platform = random.choice(["Win32", "Win64"])

    return f"""
    // 1. webdriver 플래그 제거
    Object.defineProperty(navigator, 'webdriver', {{ get: () => undefined }});

    // 2. 플러그인 목록 — 실제 Chrome처럼 보이게
    Object.defineProperty(navigator, 'plugins', {{
        get: () => {{
            const arr = [
                {{ name: 'Chrome PDF Plugin', filename: 'internal-pdf-viewer' }},
                {{ name: 'Chrome PDF Viewer', filename: 'mhjfbmdgcfjbbpaeojofohoefgiehjai' }},
                {{ name: 'Native Client', filename: 'internal-nacl-plugin' }},
            ];
            arr.__proto__ = PluginArray.prototype;
            return arr;
        }}
    }});

    // 3. 언어 설정
    Object.defineProperty(navigator, 'languages', {{
        get: () => ['ko-KR', 'ko', 'en-US', 'en']
    }});

    // 4. 화면 해상도
    Object.defineProperty(screen, 'width', {{ get: () => {w} }});
    Object.defineProperty(screen, 'height', {{ get: () => {h} }});
    Object.defineProperty(screen, 'availWidth', {{ get: () => {w} }});
    Object.defineProperty(screen, 'availHeight', {{ get: () => {h - 40} }});
    Object.defineProperty(window, 'innerWidth', {{ get: () => {w} }});
    Object.defineProperty(window, 'innerHeight', {{ get: () => {h - 100} }});

    // 5. platform
    Object.defineProperty(navigator, 'platform', {{ get: () => '{platform}' }});

    // 6. WebGL 렌더러/벤더 위장
    const origGetParam = WebGLRenderingContext.prototype.getParameter;
    WebGLRenderingContext.prototype.getParameter = function(param) {{
        if (param === 37446) return '{renderer}';  // UNMASKED_RENDERER_WEBGL
        if (param === 37445) return '{vendor}';    // UNMASKED_VENDOR_WEBGL
        return origGetParam.call(this, param);
    }};

    // 7. Canvas fingerprint 노이즈 주입
    // toDataURL/getImageData에 미세한 픽셀 변조를 추가한다
    const origToDataURL = HTMLCanvasElement.prototype.toDataURL;
    HTMLCanvasElement.prototype.toDataURL = function(type) {{
        const ctx = this.getContext('2d');
        if (ctx) {{
            const imageData = ctx.getImageData(0, 0, this.width, this.height);
            for (let i = 0; i < imageData.data.length; i += 4) {{
                imageData.data[i] = imageData.data[i] + Math.floor(Math.random() * {noise} * 255);
            }}
            ctx.putImageData(imageData, 0, 0);
        }}
        return origToDataURL.apply(this, arguments);
    }};

    // 8. chrome 객체 복원 (없으면 headless 탐지됨)
    window.chrome = {{
        runtime: {{
            PlatformOs: {{ MAC: 'mac', WIN: 'win', ANDROID: 'android', CROS: 'cros', LINUX: 'linux', OPENBSD: 'openbsd' }},
            PlatformArch: {{ ARM: 'arm', X86_32: 'x86-32', X86_64: 'x86-64' }},
            connect: function() {{}},
            sendMessage: function() {{}}
        }}
    }};

    // 9. permissions API — 실제 브라우저처럼 동작
    const origQuery = window.navigator.permissions.query;
    window.navigator.permissions.query = (params) => (
        params.name === 'notifications'
            ? Promise.resolve({{ state: Notification.permission }})
            : origQuery(params)
    );
    """


def get_random_headers_for_fingerprint() -> dict:
    """TLS 지문과 일치하는 HTTP 헤더 세트를 반환한다."""
    w, h = random.choice(_RESOLUTIONS)
    return {
        "Sec-Ch-Ua": '"Not_A Brand";v="8", "Chromium";v="120", "Google Chrome";v="120"',
        "Sec-Ch-Ua-Mobile": "?0",
        "Sec-Ch-Ua-Platform": '"Windows"',
        "Sec-Ch-Width": str(w),
        "Sec-Ch-Viewport-Width": str(w),
        "Viewport-Width": str(w),
    }
