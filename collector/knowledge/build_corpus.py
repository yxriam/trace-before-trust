"""Builds collector/knowledge/scam_cases.jsonl. Each entry: own short paraphrase of a public anti-scam page + its link.

scenarios: scenario_scoring template keys (others are distractors); signals: finding keys the case relies on.
published: as shown on the page (None when the page shows no date). Accessed 2026-11-27.
"""
import json
import sys

C = []


def add(id, scenarios, signals, org, published, url, title, title_en, summary, summary_en, verify, verify_en):
    C.append(dict(id=id, scenarios=scenarios, signals=signals, org=org, published=published, url=url, title=title, title_en=title_en,
                  summary=summary, summary_en=summary_en, verify=verify, verify_en=verify_en))


FE, PT, INV, ACC, OFF = 'family_emergency', 'partner_in_trouble', 'investment_invitation', 'account_recovery', 'offer'
add('acma-hi-mum-2024', [FE], ['relations', 'contacts'], 'ACMA (Australia)', '2024-01', 'https://acma.gov.au/articles/2024-01/scam-alert-re-emergence-hi-mum-scam',
    '“Hi mum”冒充子女短信再次增多', '“Hi mum” texts are back',
    '骗子以“妈妈/爸爸”称呼发短信，说手机丢了或坏了，要求改用新号码或其他应用联系，随后再开口要钱。',
    'A text greets the parent as mum or dad, claims the phone is lost or broken, moves the chat to a new number or app, then asks for money.',
    '用手机里原本存的号码打给孩子本人核实。', 'Call your child on the number already saved in your phone.')
add('acma-mum-label', [FE], ['relations', 'contacts'], 'ACMA (Australia)', None, 'https://acma.gov.au/node/4029',
    '短信发件人直接显示为“妈妈”的新变种', 'Variant where the sender shows as “Mum”',
    '新变种让诈骗短信在手机上显示为“妈妈”等家人名称，自称银行卡丢了要求转账，比一般陌生号码更难分辨。',
    'A newer version makes the scam text appear under a family label such as “Mum” and asks for a transfer after a “lost card”, which is harder to spot.',
    '涉及转账时一律打电话给家人本人确认。', 'For any transfer request, phone the family member directly first.')
add('anz-nz-hi-mum-2025', [FE], ['relations', 'contacts'], 'ANZ New Zealand', '2025-03',
    'https://www.anz.co.nz/banking-with-anz/banking-safely/recognise-scams-fraud/latest-scams/march-2025-hi-mum-scams/',
    'ANZ 新西兰：“Hi Mum”冒充家人诈骗', 'ANZ NZ: “Hi Mum” family impersonation',
    'ANZ 新西兰提醒客户留意冒充家人的转账请求，付款前用收款人姓名核对（Confirmation of Payee）确认账户名与家人一致，并拉黑骗子号码。',
    'ANZ NZ warns about family-impersonation payment requests: use Confirmation of Payee to check the account name matches your relative, and block the number.',
    '付款前看收款账户名是否与家人一致。', 'Check that the payee name matches your relative before paying.')
add('anz-au-code-word', [FE], ['relations', 'media_sample'], 'ANZ Australia', None,
    'https://www.anz.com.au/personal/financial-wellbeing/hub/articles/hi-mum-its-me-scam/',
    '和家人约定只有彼此知道的暗号', 'Agree a family code word',
    'ANZ 建议家人之间约定一个只有彼此知道的暗号；有人自称家人求助时先问暗号，以识别冒充。',
    'ANZ suggests a code word only your family knows; when someone claims to be family and asks for help, ask for it.',
    '问暗号，答不上就挂断。', 'Ask for the code word; hang up if they cannot give it.')
add('ftc-voice-clone-family', [FE], ['media_sample', 'relations'], 'US FTC', '2023-03', 'https://consumer.ftc.gov/scams/family-emergency-scams',
    'FTC：用 AI 克隆亲人声音伪造紧急求助', 'FTC: AI voice clones in family-emergency calls',
    'FTC 警告：只需一段网上公开的亲人短音频，骗子就能克隆其声音，打电话假装出事要钱，常要求电汇、加密货币或礼品卡。',
    'The FTC warns a short clip of a relative’s voice posted online is enough to clone it; the caller fakes an emergency and asks for wire, crypto or gift cards.',
    '挂断后用已知号码回拨本人；联系不上就找其他家人确认。', 'Hang up and call the person on a number you know; if unreachable, check with other family.')
add('fbi-ic3-genai-2024', [FE, PT, INV], ['media_sample', 'relations'], 'FBI IC3', '2024-12', 'https://www.ic3.gov/PSA/2024/PSA241203',
    'FBI：犯罪分子用生成式 AI 实施金融诈骗', 'FBI: criminals use generative AI for financial fraud',
    'FBI 公告列出 AI 生成的文字、照片、语音和视频被用于恋爱、投资和冒充亲人诈骗，建议少公开自己的图像和声音、把社交账号设为私密。',
    'The FBI notice lists AI text, images, voice and video used in romance, investment and relative-impersonation fraud, and advises limiting public images and voice and making accounts private.',
    '减少公开的人脸和声音素材，账号设为仅好友可见。', 'Limit public face and voice material; restrict who can see your accounts.')
add('mps-ai-video-son-2026', [FE], ['media_sample', 'relations'], '公安部网安局（北京日报报道）', '2026-03-17', 'https://news.bjd.com.cn/2026/03/17/11636074.shtml',
    '公安部：“儿子”视频通话求助，母亲被骗 50 万元', 'Ministry of Public Security: mother loses ¥500k to a faked video call from her “son”',
    '骗子盗用儿子账号，用 AI 换脸和声音克隆合成视频，以急需认购股权为由让母亲转账；网警提示单一视频通话不可作为身份证明。',
    'Using the son’s stolen account, scammers synthesised his face and voice in a video call and asked his mother for money; police say one video call is not proof of identity.',
    '涉及转账，用原有联系方式或多个渠道再核实一次。', 'Before any transfer, re-verify through the original contact method or several channels.')
add('baotou-ai-friend-2023', [FE], ['media_sample', 'relations'], '包头市公安局（第一财经报道）', '2023-05', 'https://www.yicai.com/news/101764444.html',
    '包头警方：AI 换脸冒充好友视频，骗走 430 万元', 'Baotou police: AI face-swapped “friend” video call, ¥4.3m lost',
    '骗子通过新加的微信号，用 AI 换脸冒充好友视频通话，以借公司账户过账为由，让事主未核实到账就转出 430 万元。',
    'Through a newly added WeChat account, a face-swapped “friend” asked to route a bid deposit through the victim’s company account; ¥4.3m was sent before the incoming funds were checked.',
    '先打电话给好友本人，并确认款项真的到账。', 'Phone the friend directly and confirm money has actually arrived.')
add('isc-ai-faceswap-2023', [FE], ['media_sample'], '中国互联网协会', '2023-05-24', 'https://www.cls.cn/detail/1358946',
    '中国互联网协会：警惕“AI 换脸”“AI 换声”新骗局', 'Internet Society of China: beware AI face and voice swaps',
    '协会提醒，深度合成产品增多后，伪造音视频被用于诈骗；不要轻易提供人脸、指纹等生物信息，转账前不要只凭单一沟通渠道。',
    'As deep-synthesis tools spread, faked audio and video are used in fraud; do not hand out face or fingerprint data, and never pay on one channel alone.',
    '不只凭一个渠道就转账。', 'Do not pay based on a single channel.')
add('bnz-safe-words-2025', [FE], ['media_sample', 'relations'], 'BNZ', '2025-11-25', 'https://www.bnz.co.nz/about-us/news/ai-scam-fears-drive-shift-in-new-zealanders-online-behaviour',
    'BNZ 调查：新西兰人开始用家庭暗号防声音克隆', 'BNZ survey: Kiwis adopt family safe words against voice cloning',
    'BNZ 调查显示，深度伪造和 AI 声音克隆是新西兰人最担心的 AI 骗局之一，少数人已和家人朋友设置安全暗号。',
    'BNZ research finds deepfakes and AI voice cloning among Kiwis’ top AI-scam worries; some have already set safe words with family and friends.',
    '和家人设置安全暗号。', 'Set a safe word with family.')
add('consumer-nz-cloned-profile', [FE, ACC], ['impersonation', 'media_sample'], 'Consumer NZ', None, 'https://consumer.org.nz/articles/clone-wars-what-to-do-about-fake-facebook-pages',
    '克隆 Facebook 主页向好友借钱', 'Cloned Facebook profiles asking friends for money',
    '最常见的做法是复制个人主页的名字和头像，再向其好友发请求骗钱；发现后应向平台和 Netsafe 举报并告知本人。',
    'The usual pattern copies a person’s name and photos and then asks their friends for money; report it to the platform and Netsafe and tell the real person.',
    '收到“已是好友”的人再次加好友，先通过别的方式确认。', 'If an existing friend sends a new request, confirm with them another way.')
add('nzpolice-fake-profiles-2016', [FE, ACC], ['impersonation', 'contacts'], 'NZ Police & Netsafe', '2016-03-24', 'https://www.police.govt.nz/news/release/beware-fake-facebook-profiles',
    '新西兰警方：被盗或伪造的 Facebook 账号在增多', 'NZ Police: hacked and fake Facebook profiles on the rise',
    '警方和 Netsafe 提醒，被盗和伪造的 Facebook 账号越来越多被用来骗钱，即使对方是 Facebook 好友，也不要轻信网上的借钱请求。',
    'Police and Netsafe warn hacked and fake Facebook profiles are increasingly used to take money; do not trust online money requests even from Facebook friends.',
    '对网上借钱请求先线下核实。', 'Verify any online money request offline.')
add('scamwatch-relationship', [PT], ['remote_relation'], 'Scamwatch (Australia)', None, 'https://www.scamwatch.gov.au/types-of-scams/relationship-scams',
    'Scamwatch：恋爱和交友诈骗的预警信号', 'Scamwatch: relationship scam warning signs',
    '对方关系推进很快、频繁示爱，随后以各种理由要钱，或让你替他转账（可能是洗钱）。',
    'They move fast and love-bomb, then ask for money or ask you to move money for them, which can be money laundering.',
    '从未见面的人要钱或要你代转账，一律拒绝。', 'Never send or move money for someone you have not met.')
add('scamwatch-relationship-campaign', [PT], ['remote_relation'], 'Scamwatch (Australia)', None,
    'https://www.scamwatch.gov.au/about-us/news-and-alerts/spot-the-signs-of-a-relationship-scam',
    'Scamwatch：长期恋爱骗局会编造急事', 'Scamwatch: long-term romance scams invent a crisis',
    '骗子用数月甚至数年建立亲密关系，再编造医疗急事、工作或出行问题要钱；不要给出密码、验证码或证件。',
    'The scammer builds closeness over months or years, then invents a medical, work or travel crisis; never share passwords, codes or ID.',
    '告诉信任的朋友或家人，骗子依赖保密。', 'Tell someone you trust; scammers rely on secrecy.')
add('netsafe-romance', [PT], ['remote_relation'], 'Netsafe', '2024-02', 'https://netsafe.org.nz/scams/romance-scams',
    'Netsafe：识别恋爱诈骗', 'Netsafe: understanding romance scams',
    'Netsafe 的指南介绍恋爱诈骗常见手法，提醒骗子还可能让受害人在不知情下帮其转移赃款，并为担心家人的亲友提供建议。',
    'Netsafe’s guide covers common romance-scam tactics, warns victims may be used to move criminal money, and advises worried families.',
    '向 Netsafe 求助：0508 638 723。', 'Get help from Netsafe: 0508 638 723.')
add('ftc-romance-ai', [PT], ['remote_relation', 'media_sample'], 'US FTC', None, 'https://consumer.ftc.gov/node/328757',
    'FTC：AI 让恋爱诈骗更难识别', 'FTC: AI makes romance scams harder to spot',
    'FTC 提醒恋爱骗子会借助 AI 生成内容，建议对对方头像做反向图片搜索，看是否对应别的名字或信息不符。',
    'The FTC notes romance scammers may use AI; reverse-search the profile photo to see if it belongs to another name.',
    '对头像做反向图片搜索。', 'Reverse-image-search the profile photo.')
add('consumer-nz-romance', [PT], ['remote_relation'], 'Consumer NZ', None, 'https://www.consumer.org.nz/articles/looking-for-love-beware-of-romance-scams',
    'Consumer NZ：新西兰恋爱诈骗人均损失很高', 'Consumer NZ: romance scams cost Kiwis heavily',
    '根据 Netsafe 数据，新西兰恋爱诈骗每位受害人平均损失约 1.8 万纽币；向亲友说出网恋情况有助于及早发现。',
    'Netsafe data put the average New Zealand romance-scam loss near NZ$18,700 per victim; talking to friends and family helps spot it early.',
    '把网恋情况告诉亲友。', 'Tell friends and family about the online relationship.')
add('mps-top10-2026', [PT, INV, OFF, FE], ['investment_interest', 'job', 'remote_relation'], '公安部（澎湃新闻报道）', '2026-06-12',
    'https://m.thepaper.cn/newsDetail_forward_33364581',
    '公安部：十类高发电诈占全部案件 85%', 'Ministry of Public Security: ten scam types make up 85% of cases',
    '最高发的十类包括刷单返利、虚假投资理财、网络婚恋交友、冒充领导熟人等；刷单返利发案最多，虚假投资理财损失最高，另有远程控制 App 盗刷手法。',
    'The top ten types include task-for-pay, fake investment, online romance and impersonating a boss or acquaintance; fake investment causes the largest losses, and remote-control apps are used to drain accounts.',
    '不点陌生链接，不在官方商店之外下载 App。', 'Do not open unknown links or install apps from outside official stores.')
add('fma-scam-basics', [INV], ['investment_interest'], 'FMA New Zealand', None, 'https://www.fma.govt.nz/scams/scam-basics/',
    'FMA：没有任何投资能保证收益', 'FMA: no investment return is guaranteed',
    '新西兰金融市场管理局提醒，所有投资都有风险，声称零风险或保证收益的基本都是骗局。',
    'New Zealand’s FMA says every investment carries risk; a promise of no risk or guaranteed returns is almost certainly a scam.',
    '在 FSPR 上查对方是否注册。', 'Check the Financial Service Providers Register.')
add('fma-fake-platforms-2025', [INV], ['investment_interest'], 'FMA New Zealand', '2025-11-26', 'https://www.fma.govt.nz/library/warnings-and-alerts/fake-investment-platforms-2',
    'FMA：虚假在线投资平台', 'FMA: fake online investment platforms',
    '骗子建大量假交易网站，承诺快速高收益，先收本金，再以各种费用继续收钱。',
    'Scammers run hundreds of fake trading sites promising quick profits, take the deposit and then keep charging further payments.',
    '承诺不切实际的收益就是警报。', 'Unrealistic returns are a red flag.')
add('fma-impersonator-ads-2025', [INV], ['investment_interest', 'media_sample'], 'FMA New Zealand', '2025-08-22',
    'https://www.fma.govt.nz/news/all-releases/media-releases/surge-of-impersonator-social-media-investment-scams/',
    'FMA：社交媒体广告冒充名人和财经评论员推荐投资', 'FMA: social ads impersonate public figures to sell investments',
    '骗子在 Meta 等平台投放广告，冒充新西兰名人、记者、政治人物和财经评论员推荐投资，部分使用深度伪造视频。',
    'Scam ads, mainly on Meta platforms, impersonate New Zealand celebrities, journalists, politicians and financial commentators, some with deepfake video.',
    '不点广告链接，不留个人信息，向平台和 FMA 举报。', 'Do not click or share details; report to the platform and the FMA.')
add('fma-pump-dump-2025', [INV], ['investment_interest'], 'FMA New Zealand', '2025-10-06',
    'https://www.fma.govt.nz/news/all-releases/media-releases/pump-and-dump-scam-nets-kiwi-investors/',
    'FMA：拉人进“投资群”的拉高出货骗局', 'FMA: pump-and-dump via fake investor chat groups',
    '广告冒充商界人士，邀请投资者进入假投资交流群，跟着“老师”买入后被高位出货。',
    'Ads impersonating a business leader invite investors into a fake chat group where they are steered into a stock that is then dumped.',
    '对社交媒体上的投资建议保持警惕。', 'Be wary of investment tips on social media.')
add('fma-red-flags-2026', [INV], ['investment_interest', 'contacts'], 'FMA New Zealand', '2026-11-10', 'https://www.fma.govt.nz/library/campaigns/fraud-awareness-week-2026/',
    'FMA 反诈周：投资骗局的红旗信号', 'FMA Fraud Awareness Week: investment red flags',
    '不请自来的投资邀约、保证高收益低风险、催促立刻决定、说不清资金去向，都是投资骗局信号。',
    'Unsolicited offers, guaranteed high returns with little risk, pressure to act now and unclear destination of funds all signal an investment scam.',
    '先停下来，向持牌顾问咨询。', 'Pause and consult a licensed adviser.')
add('ncsc-nz-investment-remote', [INV, ACC], ['investment_interest', 'contacts'], 'NCSC New Zealand', None, 'https://www.ncsc.govt.nz/alerts/investment-scam-linked-to-remote-access/',
    'NCSC：投资骗局诱导安装远程控制软件', 'NCSC NZ: investment scam linked to remote access',
    '骗子自称新西兰银行、投资公司或金融机构员工，以投资为名诱导受害人安装远程访问软件。',
    'Scammers pose as staff of a New Zealand bank, investment firm or financial provider and get victims to install remote-access software.',
    '任何人要求远程控制你的设备，立刻挂断。', 'Hang up on anyone asking for remote access to your device.')
add('mps-top10-2024', [INV, OFF], ['investment_interest', 'job', 'orders'], '公安部（新华网）', '2024-06-25',
    'https://www.news.cn/politics/20240625/4499f6a5376f44b4ae43086b44562510/c.html',
    '公安部公布十大高发电信网络诈骗类型（2024）', 'Ministry of Public Security: ten most common scam types (2024)',
    '2023 年受害者平均 37 岁；刷单返利发案和损失都最多，虚假网络投资理财个案损失最大，虚假购物服务明显上升。',
    'Victims averaged 37 years old in 2023; task-for-pay scams led in cases and losses, fake investment had the largest single losses, fake shopping rose.',
    '刷单、投资返利一律不碰。', 'Avoid any paid-task or rebate scheme.')
add('anz-nz-phishing-safe-account-2024', [ACC], ['credentials', 'contacts'], 'ANZ New Zealand', '2024-04-05',
    'https://anz.com.au/newsroom/new-zealand/2024/04/Beware-of-phishing-scams',
    'ANZ：钓鱼网站之后接着冒充反诈团队来电', 'ANZ: phishing followed by a fake fraud-team call',
    '受害人在假网站输入资料后，接到冒充 ANZ 反诈团队的电话，被要求把钱转入“安全账户”；任何人都不该拿到你的双重验证码，警察也不行。',
    'After entering details on a fake site, victims get a call from a fake ANZ fraud team asking them to move money to a “safe account”; never give two-factor codes to anyone, even police.',
    'ANZ 从不要求转到安全账户。', 'ANZ never asks you to move money to a safe account.')
add('anz-nz-number-spoof-2026', [ACC], ['credentials', 'contacts'], 'ANZ New Zealand', '2026-08',
    'https://www.anz.co.nz/banking-with-anz/banking-safely/recognise-scams-fraud/latest-scams/august-2026-anz-phone-number-impersonation-scam/',
    'ANZ：来电显示可伪装成真实的 ANZ 号码', 'ANZ: scam calls can show a genuine ANZ number',
    '即使来电号码看起来是 ANZ 官方号码，也可能是骗子；ANZ 不会索要登录信息、完整卡号、验证码，也不会要求远程控制或共享屏幕。',
    'Even if the caller ID shows a real ANZ number it may be a scam; ANZ never asks for logins, full card details, codes, remote access or screen sharing.',
    '用 ANZ Caller Check 核验，或挂断后自己拨官方号码。', 'Use ANZ Caller Check, or hang up and call the official number yourself.')
add('anz-nz-whatsapp-2026', [ACC], ['credentials', 'contacts'], 'ANZ New Zealand', '2026-03',
    'https://www.anz.co.nz/banking-with-anz/banking-safely/recognise-scams-fraud/latest-scams/march-2026-anz-impersonation-whatsapp-scams/',
    'ANZ：通过 WhatsApp 冒充银行', 'ANZ: bank impersonation over WhatsApp',
    '冒充银行的骗局在增加，包括通过 WhatsApp 等非官方渠道联系；ANZ 不会通过非官方渠道联系客户。',
    'Bank impersonation is rising, including contact over WhatsApp; ANZ never contacts customers through unofficial channels.',
    '从官网找号码联系银行。', 'Contact the bank using details from its official website.')
add('ncsc-ie-whatsapp-code-2024', [ACC], ['credentials', 'contacts', 'relations'], 'NCSC Ireland', '2024-08-22', 'https://ncsc.gov.ie/pdfs/2408200156_WhatsApp_Scam_Advice.pdf',
    '冒充好友骗取 WhatsApp 验证码', 'WhatsApp verification-code scam via a friend’s account',
    '骗子用已被盗的好友账号联系你，请你转发刚收到的验证码，拿到后即可接管你的账号并继续骗你的联系人。',
    'Using a friend’s hijacked account, the scammer asks you to forward a code you just received; with it they take over your account and target your contacts.',
    '验证码当作密码，谁都不给；开启两步验证。', 'Treat codes like passwords and enable two-step verification.')
add('fma-number-spoof-bank', [ACC], ['contacts'], 'FMA New Zealand', None, 'https://www.fma.govt.nz/investors/scams/protect-yourself/',
    'FMA：骗子盗用 FMA 电话号码冒充银行反诈团队', 'FMA: its phone number spoofed to impersonate bank fraud teams',
    'FMA 警告，骗子把来电号码伪装成 FMA 的号码，冒充新西兰银行的反诈团队。',
    'The FMA warns scammers are spoofing its phone number while posing as New Zealand bank fraud teams.',
    '挂断后自己拨打官方号码。', 'Hang up and call the official number yourself.')
add('beijing-police-cs-refund-2025', [ACC], ['orders', 'contacts'], '北京市公安局（新华网）', '2025-07-10',
    'https://www.news.cn/legal/20250710/4fc84c9992ed412a86ee16d3a6444f35/c.html',
    '北京警方：“客服 + 关闭服务 = 诈骗”', 'Beijing police: “customer service + cancel a service = scam”',
    '骗子冒充平台或快递客服，以取消会员或保障服务扣费为由诱导联系；官方客服不会要求下载其他软件、共享屏幕或加社交好友。',
    'Scammers pose as platform or courier support about cancelling a paid service; real support never asks you to install apps, share your screen or add them on social media.',
    '记住“客服 + 关闭服务 = 诈骗”。', 'Remember: support + cancel a service = scam.')
add('ftc-task-scams-2024', [OFF], ['job'], 'US FTC', '2024-12', 'https://ftc.gov/news-events/data-visualizations/data-spotlight/2024/12/paying-get-paid-gamified-job-scams-drive-record-losses',
    'FTC：“先交钱才能领工资”的任务刷单骗局', 'FTC: “pay to get paid” gamified job scams',
    '骗子用意外的短信或 WhatsApp 提供线上“任务”工作，如点赞、评分；页面显示的收益是假的，要先充值才能提现。',
    'An unexpected text or WhatsApp offers online “tasks” like liking or rating; the earnings shown are fake and you must deposit money to withdraw.',
    '任何要你先付钱才能拿报酬的工作都是骗局。', 'Any job that makes you pay to get paid is a scam.')
add('ftc-task-scams-2025', [OFF], ['job'], 'US FTC', '2025-08', 'https://consumer.ftc.gov/consumer-alerts/2025/08/how-spot-and-avoid-task-scams',
    'FTC：如何识别任务骗局', 'FTC: how to spot task scams',
    '正规公司不会花钱请你给东西点赞或好评；凡是通过陌生短信招聘、把工作做成游戏升级的，都应警惕。',
    'No honest company pays you to like or rate things; be wary of job offers from unexpected messages that feel like a game.',
    '忽略陌生短信或 WhatsApp 的招聘。', 'Ignore unexpected job texts or WhatsApp messages.')
add('nzpolice-rental-chinese-2024', [OFF], ['rent', 'city'], 'NZ Police', '2024-03-04',
    'https://www.police.govt.nz/news/release/rental-scammers-targeting-chinese-people-seeking-new-zealand-accommodation',
    '新西兰警方：针对来新华人的租房诈骗', 'NZ Police: rental scam targeting Chinese newcomers',
    '骗子冒充房东或中介，在华人论坛发帖，让人在国内签假租约并汇款，还称有本地租客竞争要求再付款；人到新西兰才发现房子已有人住。',
    'Posing as landlords or agents on a Chinese-language forum, scammers have renters sign fake agreements and pay from overseas, then demand more citing a local rival.',
    '请在新西兰的亲友先看房，再付款。', 'Have someone in New Zealand view the property before paying.')
add('trademe-flatmates-2026', [OFF], ['rent', 'trade'], 'Trade Me', '2026-01-21', 'https://www.trademe.co.nz/c/trust-safety/news/watch-for-flatmates-and-rentals-scammers',
    'Trade Me：冒充租客多付押金再要求退款', 'Trade Me: fake tenants overpay the bond and ask for a refund',
    '“租客”急着不看房就付押金，然后谎称多付了钱要你退差额，付款本身来自盗用资金或根本不存在。',
    'A “tenant” rushes to pay the bond sight unseen, then claims an overpayment and asks for the difference back; the original payment is stolen or fake.',
    '多付款先找银行确认，不要退款。', 'Talk to your bank before refunding any overpayment.')
add('realestate-nz-deposit', [OFF], ['rent'], 'realestate.co.nz', None, 'https://www.realestate.co.nz/about/staying-safe',
    'realestate.co.nz：看房和签约前不要付定金', 'realestate.co.nz: no deposit before viewing and signing',
    '在亲自看房、签正式合同之前，不要付任何押金或订金；可以查中介在房地产管理局（REA）的注册号。',
    'Do not pay a bond or holding fee before you have viewed in person and signed a formal agreement; check the agent’s REA licence.',
    '查中介执照号。', 'Check the agent’s licence number.')
add('kiwibank-marketplace', [OFF], ['trade', 'orders'], 'Kiwibank', None, 'https://www.kiwibank.co.nz/help/fraud-scams/types-of-scams/online-sellers-and-buyers/',
    'Kiwibank：网上买卖的多付款和假付款截图', 'Kiwibank: overpayment and fake payment screenshots',
    '骗子以买家身份声称多付了钱，发截图要你退差价；付款截图是假的。新注册或资料空白的账号要警惕。',
    'A “buyer” claims to have overpaid and sends a screenshot asking for the excess back; the payment is fake. Be wary of new or empty profiles.',
    '钱到账前不发货、不退款。', 'Do not ship or refund until funds have actually cleared.')
add('netsafe-facebook-trading', [OFF], ['trade', 'impersonation'], 'Netsafe', None, 'https://netsafe.org.nz/?p=1626',
    'Netsafe：Facebook 买卖群里的假卖家', 'Netsafe: fake sellers in Facebook buy-and-sell groups',
    '骗子在买卖群或 Marketplace 用自己的或伪造的主页冒充卖家，会刻意加好友和发照片让主页看起来真实。',
    'Scammers pose as sellers in buy-and-sell groups or Marketplace with real or fake profiles padded with friends and photos.',
    '新建或资料不全的主页要特别小心。', 'Treat new or incomplete profiles with care.')
add('nzpost-marketplace-2023', [OFF], ['trade', 'credentials'], 'NZ Post（Newshub 报道）', '2023-09',
    'https://newshub.co.nz/home/money/2023/09/new-zealand-post-issues-warning-as-payment-scam-circulates-facebook-marketplace.html',
    'NZ Post：不代收 Marketplace 货款', 'NZ Post does not process Marketplace payments',
    '“买家”发来假冒 NZ Post 的收款链接，诱导卖家选择银行登录，从而盗取网银信息。',
    'A “buyer” sends a fake NZ Post payment link that leads the seller to a bank login page to steal credentials.',
    '不要通过别人发的链接登录网银。', 'Never log in to your bank through a link someone sent you.')
add('mps-fake-authority-2023', ['authority_impersonation'], ['birthday', 'contacts'], '公安部（安全内参转载）', '2023-06-15', 'https://www.secrss.com/articles/55683',
    '冒充公检法要求转入“安全账户”', 'Fake police demand transfers to a “safe account”',
    '骗子用非法获取的身份信息冒充公检法，称受害人涉嫌洗钱，要求保密并把钱转到“安全账户”配合调查。',
    'Using illegally obtained personal data, scammers pose as police or prosecutors, accuse the victim of money laundering and demand transfers to a “safe account”.',
    '公检法不会电话办案，也没有安全账户。', 'Police do not handle cases by phone and there is no “safe account”.')
add('mps-fake-loan-2024', ['loan'], ['transaction'], '公安部（新华网）', '2024-06-25', 'https://www.news.cn/politics/20240625/4499f6a5376f44b4ae43086b44562510/c.html',
    '虚假网络贷款：先交手续费', 'Fake loans that demand upfront fees',
    '骗子发布“免征信、快速放贷”广告，诱导下载假贷款 App，再以手续费、保证金为由要求转账。',
    'Ads promise fast loans with no credit check, lead to a fake loan app, then demand fees or deposits.',
    '正规贷款放款前不收费。', 'Real lenders do not charge fees before paying out.')
add('ic3-fake-ic3-2026', ['recovery_scam'], ['media_sample'], 'FBI IC3', '2026-07-20', 'https://www.ic3.gov/PSA/2026/PSA260720',
    'FBI：冒充 FBI 的“追回损失”二次诈骗', 'FBI: fake FBI staff target scam victims again',
    '骗子冒充 FBI 人员，在社交平台发布深度伪造视频并引导受害人到仿冒的 IC3 网站“报案”，再次行骗。',
    'Scammers impersonate FBI staff, post deepfake videos on social media and steer victims to a spoofed IC3 site to defraud them again.',
    '直接在地址栏输入 ic3.gov。', 'Type ic3.gov directly into the address bar.')

if __name__ == '__main__':
    ids = [c['id'] for c in C]
    assert len(ids) == len(set(ids))
    with open(sys.argv[1], 'w', encoding='utf-8', newline='\n') as f:
        for c in C:
            f.write(json.dumps(c, ensure_ascii=False) + '\n')
    print(len(C), 'entries')
