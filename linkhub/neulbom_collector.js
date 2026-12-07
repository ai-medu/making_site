/* 늘봄허브에 로그인한 화면에서 즐겨찾기로 실행: 광주·전남 모집공고를 읽어 우리 사이트로 보냄 (읽기만 함) */
(async () => {
  const OUR = '__ORIGIN__';
  const HUB = 'https://neulbomhub.kosac.re.kr';
  if (location.origin !== HUB) {
    alert('늘봄허브에 로그인한 화면에서 눌러 주세요.');
    return;
  }

  let ready = false;
  let result = null;
  let win = null;
  const send = () => {
    if (ready && result) win.postMessage({ type: 'neulbom-posts', version: 2, posts: result }, OUR);
  };
  if (window.__neulbomHandler) window.removeEventListener('message', window.__neulbomHandler);
  window.__neulbomHandler = (e) => {
    if (e.origin === OUR && e.data && e.data.type === 'neulbom-ready') {
      ready = true;
      send();
    }
  };
  window.addEventListener('message', window.__neulbomHandler);

  win = window.open(OUR + '/linkhub/neulbom/import/?receive=1', 'neulbom_import');
  if (!win) {
    alert('팝업이 차단되었습니다. 늘봄허브의 팝업을 허용한 뒤 다시 눌러 주세요.');
    return;
  }

  const box = document.createElement('div');
  box.style.cssText = 'position:fixed;right:16px;bottom:16px;z-index:99999;background:#1e293b;color:#fff;padding:14px 18px;border-radius:10px;font-size:15px';
  document.body.appendChild(box);
  const show = (text) => { box.textContent = text; };

  const sleep = (ms) => new Promise((r) => setTimeout(r, ms));
  const load = async (url, options) => {
    const res = await fetch(url, Object.assign({ credentials: 'same-origin' }, options));
    if (!res.ok || res.url.includes('login.do')) throw new Error('늘봄허브 로그인이 필요합니다.');
    return new DOMParser().parseFromString(await res.text(), 'text/html');
  };
  const cellText = (td) => {
    const copy = td.cloneNode(true);
    const label = copy.querySelector('span.w_hidden');
    if (label) label.remove();
    return copy.textContent.replace(/\s+/g, ' ').trim();
  };

  try {
    show('공고 목록을 읽는 중…');
    const today = new Date(Date.now() + 9 * 3600 * 1000).toISOString().slice(0, 10);
    const form = (await load('/prrg/papr/papr/paprListPage.do')).getElementById('searchFrm');
    if (!form) throw new Error('공고 목록 화면 구조가 바뀌었습니다.');

    const found = new Map();
    for (const [code, name] of [['R0500', '광주'], ['R1300', '전남']]) {
      let closedPages = 0;
      for (let page = 1; page <= 60 && closedPages < 2; page++) {
        show(name + ' 공고 목록을 읽는 중… ' + page + '쪽');
        const params = new URLSearchParams(new FormData(form));
        params.set('list_oper_rgn_lclsf_cd', code);
        params.set('list_oper_rgn_mclsf_cd', '');
        params.set('miv_pageNo', page);
        params.set('miv_pageSize', '10');
        const doc = await load('/prrg/papr/papr/paprListPgng.do', {
          method: 'POST',
          headers: { 'Content-Type': 'application/x-www-form-urlencoded', 'X-Requested-With': 'XMLHttpRequest' },
          body: params.toString(),
        });
        const rows = doc.querySelectorAll('div.boardlist table tbody tr');
        if (!rows.length) break;
        let open = 0;
        rows.forEach((row) => {
          const cells = row.querySelectorAll('td.flex');
          const link = row.querySelector('td.title_box .title a');
          if (cells.length < 4 || !link) return;
          const id = (link.getAttribute('onclick') || '').match(/paprDetail\('E',\s*'([^']+)'\)/);
          const period = cellText(cells[3]).replace(/\s/g, '');
          const end = period.split('~')[1];
          if (!id || !end || end < today) return;
          open++;
          found.set(id[1], {
            mng_no: id[1],
            title: link.textContent.trim(),
            region: cellText(cells[0]),
            school_name: cellText(cells[1]),
            post_date: period,
            status: cellText(cells[cells.length - 1]),
          });
        });
        closedPages = open ? 0 : closedPages + 1;
        await sleep(200);
      }
    }

    const posts = Array.from(found.values());
    for (let i = 0; i < posts.length; i++) {
      show('상세 내용을 읽는 중… ' + (i + 1) + ' / ' + posts.length);
      const doc = await load('/prrg/papr/papr/paprDetail.do?mode=E&prgrm_pbanc_mng_no=' + encodeURIComponent(posts[i].mng_no));
      const th = Array.from(doc.querySelectorAll('th')).find((t) => t.textContent.includes('요일/시간대'));
      const table = th && Array.from(doc.querySelectorAll('table')).find((t) => th.compareDocumentPosition(t) & Node.DOCUMENT_POSITION_FOLLOWING);
      const days = [];
      if (table) {
        const names = Array.from(table.querySelectorAll('thead th')).slice(1).map((h) => h.textContent.trim());
        const marked = new Set();
        table.querySelectorAll('tbody tr').forEach((row) => {
          row.querySelectorAll('td').forEach((td, idx) => { if (td.textContent.includes('●')) marked.add(idx); });
        });
        names.forEach((name, idx) => { if (marked.has(idx)) days.push(name); });
      }
      posts[i].weekday = days.join(', ');
      posts[i].attachments = Array.from(doc.querySelectorAll('a[href*="fileDownLoad.do"]')).map((a) => ({
        name: a.textContent.trim() || '첨부파일',
        url: new URL(a.getAttribute('href'), HUB).href,
      }));
      await sleep(200);
    }

    result = posts;
    show(posts.length + '건을 읽었습니다. 새로 열린 창에서 등록 결과를 확인하세요.');
    send();
    setTimeout(() => {
      if (!ready) show('등록 창이 응답하지 않습니다. 우리 사이트에 관리자로 로그인한 뒤 다시 눌러 주세요.');
    }, 8000);
  } catch (error) {
    box.remove();
    alert('가져오기 실패: ' + error.message);
  }
})();
