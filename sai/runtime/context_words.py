"""The words that Personal Context goes by when no mark and no retrieval service decides."""

from __future__ import annotations

import re

from sai.text_fold import fold_script

#: The words that name a limit on the body. An answer that forgets one can hurt, so with no service it comes with every
#: question. shortcut: a limit in other words ("a bad back") is not known by words, only by HybridRetriever.bearing.
BODY_LIMIT = re.compile(
    fold_script(
        "過敏|[糖質醇]不耐|不耐症|[受拉扭燙燒骨]傷|受過傷|舊傷|骨折|手術|開刀|懷孕|孕婦|哺乳|氣喘|糖尿病|[高低]血壓|心臟病|癲癇|椎間盤"
        "|關節炎|疾病|慢性病|病史|服藥|吃藥|用藥(?![妝品])|忌口|身心障礙|[開動]過刀"
        "|(?:不能|不可以|無法|沒辦法)再?(?:吃(?!虧)|喝|提(?![到及前早供出高問案])|搬(?!家)|抬|蹲|久站|久坐|運動)"
    )
    + r"|\b(?:allerg|intoleran|injur|pregnan|breastfe|asthma|diabet|epilep|arthritis|hypertension|surger|medication"
    r"|disease|disabilit|celiac|coeliac|(?:can[’']?t|cannot|can not|must not|mustn[’']?t|unable to) (?:eat|drink|lift)\b)",
    re.IGNORECASE,
)

ALLERGY = re.compile(fold_script("過敏|不耐") + r"|\b(?:allerg|intoleran)", re.IGNORECASE)

#: A LANGUAGE item nearly always names a language, so that name alone does not make it fit the question.
LANGUAGE_NAME = re.compile(
    fold_script(
        "[中英日韓法德俄泰台][文語]|[國華粵客]語|[繁簡]體(?:中文)?|普通話|廣東話|閩南語|客家話|西班牙[文語]|越南[文語]|印尼[文語]"
    )
    + r"|\b(?:english|chinese|mandarin|cantonese|taiwanese|japanese|korean|french|german|spanish|russian|thai"
    r"|vietnamese|indonesian|portuguese|italian)\b",
    re.IGNORECASE,
)
