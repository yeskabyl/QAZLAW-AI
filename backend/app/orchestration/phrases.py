"""Fixed sentences that code puts into a report, in the three languages.

A model never writes these. The Kazakh texts have not been proofread by a native speaker yet.
"""

from collections.abc import Mapping
from enum import StrEnum
from types import MappingProxyType

from app.schemas.base import AgentId, Language
from app.schemas.contract import Rejection
from app.schemas.run import Failure

_RU, _KZ, _EN = Language.RU, Language.KZ, Language.EN


MODEL_PROVIDER = "Anthropic (Claude API)"  # as people see it before they let a text leave


class Phrase(StrEnum):
    NOT_ADVICE = "not_advice"
    NOT_OFFICIAL = "not_official"
    TRANSLATION = "translation"
    COVERAGE = "coverage"
    AS_OF = "as_of"
    UNFINISHED = "unfinished"
    LEFT_OUT = "left_out"
    UNREVIEWED = "unreviewed"
    NO_FINDINGS = "no_findings"
    PARSING = "parsing"
    BLOCKED = "blocked"
    PLAIN = "plain"
    NOTHING_CONFIRMED = "nothing_confirmed"
    NOTHING_FOUND = "nothing_found"
    NO_SEARCH = "no_search"
    OUT_OF_SCOPE = "out_of_scope"
    NO_MODEL = "no_model"
    NO_MODEL_FOR_A_CONTRACT = "no_model_for_a_contract"
    REFUSED_BY_USER = "refused_by_user"
    MAY_WE_SEND = "may_we_send"
    REVIEW = "review"
    CLAUSE = "clause"
    OTHER_DATE = "other_date"
    CHANGED = "changed"
    CHANGED_ARTICLE = "changed_article"
    GONE_ARTICLE = "gone_article"
    ARTICLE = "article"
    PLACE = "place"
    COMMAND = "command"
    BLANKS = "blanks"
    NO_SUCH_CLAUSE = "no_such_clause"
    NO_SUCH_ANNEX = "no_such_annex"
    NO_SUCH_ARTICLE = "no_such_article"


_TEXTS: Mapping[Phrase, Mapping[Language, str]] = MappingProxyType(
    {
        Phrase.NOT_ADVICE: {
            _RU: "Это автоматический анализ, а не консультация юриста. Перед важным решением покажите его "
            "юристу.",
            _KZ: "Бұл автоматты талдау, заңгердің кеңесі емес. Маңызды шешім қабылдамас бұрын оны заңгерге "
            "көрсетіңіз.",
            _EN: "This is an automated analysis, not legal advice. Show it to a lawyer before an important "
            "decision.",
        },
        Phrase.NOT_OFFICIAL: {
            _RU: "Тексты взяты из базы «Әділет» (adilet.zan.kz). Применять нужно официальные публикации, "
            "поэтому сверьте формулировку с ними.",
            _KZ: "Мәтіндер «Әділет» дерекқорынан (adilet.zan.kz) алынды. Ресми жарияланымдарды қолдану "
            "керек, сондықтан мәтінді солармен салыстырыңыз.",
            _EN: "The texts come from the Adilet database (adilet.zan.kz). Only official publications are "
            "authoritative, so compare the wording with them.",
        },
        Phrase.TRANSLATION: {
            _RU: "Цитаты приведены на языке закона. Их перевод в отчёте неофициальный.",
            _KZ: "Дәйексөздер заң тілінде берілген. Олардың есептегі аудармасы ресми емес.",
            _EN: "Quotes are in the language of the law, Russian or Kazakh. The English wording in this "
            "report is an unofficial translation.",
        },
        Phrase.COVERAGE: {
            _RU: "Поиск идёт только по этим актам: {titles}. Другие законы, подзаконные акты и судебная "
            "практика не проверялись.",
            _KZ: "Іздеу тек мына актілер бойынша жүреді: {titles}. Басқа заңдар, заңға тәуелді актілер "
            "және сот тәжірибесі тексерілген жоқ.",
            _EN: "The search covers only these acts: {titles}. Other laws, secondary legislation and court "
            "practice were not checked.",
        },
        Phrase.AS_OF: {
            _RU: "Законодательство показано на дату {date}.",
            _KZ: "Заңнама {date} күнгі жағдай бойынша көрсетілген.",
            _EN: "The law is shown as of {date}.",
        },
        Phrase.UNFINISHED: {
            _RU: "Выполнено не полностью: {what}. Причина: {why}.",
            _KZ: "Толық орындалмады: {what}. Себебі: {why}.",
            _EN: "Not completed: {what}. Reason: {why}.",
        },
        Phrase.LEFT_OUT: {
            _RU: "Не вошли в анализ из-за большого объёма: {items}.",
            _KZ: "Көлемі үлкен болғандықтан талдауға енбеді: {items}.",
            _EN: "Left out of the analysis because of their length: {items}.",
        },
        Phrase.UNREVIEWED: {
            _RU: "Эти пункты договора не проверены: {items}.",
            _KZ: "Шарттың мына тармақтары тексерілмеді: {items}.",
            _EN: "These clauses of the contract were not reviewed: {items}.",
        },
        Phrase.NO_FINDINGS: {
            _RU: "Замечаний к договору нет. Это не значит, что он безопасен: проверка могла что-то не "
            "заметить. Прочитайте пункты сами.",
            _KZ: "Шарт бойынша ескертулер жоқ. Бұл оның қауіпсіз екенін білдірмейді: тексеру бірдеңені "
            "байқамай қалуы мүмкін. Тармақтарды өзіңіз оқып шығыңыз.",
            _EN: "The review has no findings. That does not mean that the contract is safe: the review may "
            "have missed something. Read the clauses yourself.",
        },
        Phrase.PARSING: {
            _RU: "Договор мог быть прочитан не полностью: {items}.",
            _KZ: "Шарт толық оқылмаған болуы мүмкін: {items}.",
            _EN: "The contract may not have been read completely: {items}.",
        },
        Phrase.BLOCKED: {
            _RU: "Часть утверждений не показана: они не прошли последнюю проверку ({count}).",
            _KZ: "Кейбір тұжырымдар көрсетілмеді: олар соңғы тексеруден өтпеді ({count}).",
            _EN: "Some statements are not shown because they did not pass the last check ({count}).",
        },
        Phrase.PLAIN: {
            _RU: "Связный текст отчёта не готов или не прошёл проверку. Поэтому утверждения показаны "
            "списком, без пояснений.",
            _KZ: "Есептің байланысқан мәтіні дайын емес немесе тексеруден өтпеді. Сондықтан тұжырымдар "
            "түсіндірмесіз, тізім түрінде көрсетілген.",
            _EN: "The written report is missing or did not pass the checks. So the statements are shown as a "
            "list, without explanations.",
        },
        Phrase.NOTHING_CONFIRMED: {
            _RU: "Подтвердить ответ не удалось. Ниже только найденные статьи, без выводов.",
            _KZ: "Жауапты растау мүмкін болмады. Төменде тек табылған баптар бар, қорытынды жоқ.",
            _EN: "No answer could be confirmed. Below are only the articles that were found, without "
            "conclusions.",
        },
        Phrase.NOTHING_FOUND: {
            _RU: "Подходящих статей закона найти не удалось.",
            _KZ: "Заңның лайықты баптарын табу мүмкін болмады.",
            _EN: "No suitable articles of the law could be found.",
        },
        Phrase.NO_SEARCH: {
            _RU: "Поиск по законодательству сейчас не работает, поэтому ответа нет. Повторите запрос позже.",
            _KZ: "Заңнамадан іздеу қазір жұмыс істемейді, сондықтан жауап жоқ. Сұрауды кейінірек қайталаңыз.",
            _EN: "The search in the legislation is not working at the moment, so there is no answer. Please "
            "try again later.",
        },
        Phrase.OUT_OF_SCOPE: {
            _RU: "Этот запрос вне задач системы. Она отвечает на вопросы о законодательстве Казахстана и "
            "проверяет договоры. Она ничего не отправляет, не подписывает и не подаёт от вашего имени.",
            _KZ: "Бұл сұрау жүйенің міндетіне кірмейді. Ол Қазақстан заңнамасы туралы сұрақтарға жауап "
            "береді және шарттарды тексереді. Ол сіздің атыңыздан ештеңе жібермейді, қол қоймайды және "
            "өтініш бермейді.",
            _EN: "This request is outside what the system does. It answers questions about the legislation "
            "of Kazakhstan and reviews contracts. It does not send, sign or file anything for you.",
        },
        Phrase.NO_MODEL: {
            _RU: "Языковая модель не подключена, поэтому анализа и выводов нет. Показаны статьи, которые по "
            "смыслу ближе всего к вопросу. Подходят ли они к вашей ситуации, никто не проверял.",
            _KZ: "Тілдік модель қосылмаған, сондықтан талдау мен қорытынды жоқ. Мағынасы бойынша сұраққа ең "
            "жақын баптар көрсетілген. Олардың сіздің жағдайыңызға сәйкестігін ешкім тексерген жоқ.",
            _EN: "No language model is connected, so there is no analysis and no conclusion. These are the "
            "articles whose meaning is closest to the question. Nobody has checked whether they fit your "
            "situation.",
        },
        Phrase.NO_MODEL_FOR_A_CONTRACT: {
            _RU: "Языковая модель не подключена, поэтому договор не проверен. Он только разделён на пункты, "
            "и к ним подобраны статьи, близкие по смыслу. Оценки рисков нет.",
            _KZ: "Тілдік модель қосылмаған, сондықтан шарт тексерілген жоқ. Ол тек тармақтарға бөлінді және "
            "оларға мағынасы жақын баптар таңдалды. Тәуекелдер бағаланған жоқ.",
            _EN: "No language model is connected, so the contract was not reviewed. It was only split into "
            "clauses, with articles that are close in meaning. Risks were not rated.",
        },
        Phrase.REFUSED_BY_USER: {
            _RU: "Вы не разрешили отправить текст договора поставщику модели, поэтому договор не проверен. "
            "Он только разделён на пункты, и к ним подобраны статьи, близкие по смыслу.",
            _KZ: "Сіз шарт мәтінін модель жеткізушісіне жіберуге рұқсат бермедіңіз, сондықтан шарт "
            "тексерілген жоқ. Ол тек тармақтарға бөлінді және оларға мағынасы жақын баптар таңдалды.",
            _EN: "You did not allow the text to be sent to the model provider, so the contract was not "
            "reviewed. It was only split into clauses, with articles that are close in meaning.",
        },
        Phrase.MAY_WE_SEND: {
            _RU: "Отправить текст договора поставщику языковой модели для проверки? Пунктов: {clauses}, "
            "знаков: {size}. Персональные данные заменены условными метками: {hidden}. Сам файл не "
            "отправляется. Метки расставлены автоматически, поэтому прочитайте текст перед ответом.",
            _KZ: "Шарт мәтінін тексеру үшін тілдік модель жеткізушісіне жіберу керек пе? Тармақтар: "
            "{clauses}, таңбалар: {size}. Дербес деректер шартты белгілермен ауыстырылды: {hidden}. Файлдың "
            "өзі жіберілмейді. Белгілер автоматты түрде қойылған, сондықтан жауап бермес бұрын мәтінді "
            "оқып шығыңыз.",
            _EN: "Send the text of the contract to the provider of the language model for the review? "
            "Clauses: {clauses}, characters: {size}. Personal data was replaced by placeholders: {hidden}. "
            "The file itself is not sent. The placeholders were set automatically, so read the text before "
            "you answer.",
        },
        Phrase.REVIEW: {
            _RU: "Проверьте договор: что в нём противоречит закону, чего не хватает и какие есть риски?",
            _KZ: "Шартты тексеріңіз: онда заңға не қайшы, не жетіспейді және қандай тәуекелдер бар?",
            _EN: "Review the contract: what conflicts with the law, what is missing and what are the risks?",
        },
        Phrase.CLAUSE: {
            _RU: "Пункт {name}: {text}",
            _KZ: "{name}-тармақ: {text}",
            _EN: "Clause {name}: {text}",
        },
        Phrase.OTHER_DATE: {
            _RU: "В начале договора стоит дата {date}, а законодательство показано на {as_of}. Если договор "
            "подписан {date}, начните проверку с этой датой.",
            _KZ: "Шарттың басында {date} күні тұр, ал заңнама {as_of} күнгі жағдай бойынша көрсетілген. "
            "Шартқа {date} күні қол қойылса, тексеруді осы күнмен бастаңыз.",
            _EN: "The contract begins with the date {date}, but the law is shown as of {as_of}. If the "
            "contract was signed on {date}, start the review with that date.",
        },
        Phrase.CHANGED: {
            _RU: "С {date} изменились: {items}. В отчёте показан прежний текст. Какая редакция применяется к "
            "вашему случаю, должен решить юрист.",
            _KZ: "{date} күнінен бері өзгерді: {items}. Есепте бұрынғы мәтін көрсетілген. Сіздің "
            "жағдайыңызға қай редакция қолданылатынын заңгер шешуі керек.",
            _EN: "Changed since {date}: {items}. The report shows the earlier text. A lawyer has to decide "
            "which edition applies to your case.",
        },
        Phrase.CHANGED_ARTICLE: {
            _RU: "«{act}», статья {article} (редакция от {date})",
            _KZ: "«{act}», {article}-бап ({date} күнгі редакция)",
            _EN: "«{act}», article {article} (edition of {date})",
        },
        Phrase.GONE_ARTICLE: {
            _RU: "«{act}», статья {article} (в нынешней редакции её нет)",
            _KZ: "«{act}», {article}-бап (қазіргі редакцияда жоқ)",
            _EN: "«{act}», article {article} (not in the current edition)",
        },
        Phrase.ARTICLE: {
            _RU: "«{act}», статья {article}",
            _KZ: "«{act}», {article}-бап",
            _EN: "«{act}», article {article}",
        },
        Phrase.PLACE: {_RU: "пункт {name}", _KZ: "{name}-тармақ", _EN: "clause {name}"},
        Phrase.COMMAND: {
            _RU: "Похоже на команду для программы, а не на условие договора: {items}. Правила проверки от "
            "этого не меняются, но прочитайте эти места сами.",
            _KZ: "Шарттың талабына емес, бағдарламаға берілген бұйрыққа ұқсайды: {items}. Тексеру ережелері "
            "бұдан өзгермейді, бірақ бұл жерлерді өзіңіз оқып шығыңыз.",
            _EN: "This looks like a command for a program and not like a term of the contract: {items}. It "
            "does not change the rules of the review, but read these places yourself.",
        },
        Phrase.BLANKS: {
            _RU: "Есть незаполненные места: {items}.",
            _KZ: "Толтырылмаған орындар бар: {items}.",
            _EN: "Some blanks are not filled in: {items}.",
        },
        Phrase.NO_SUCH_CLAUSE: {
            _RU: "Договор ссылается на пункты, которых в файле нет: {items}.",
            _KZ: "Шарт файлда жоқ тармақтарға сілтеме жасайды: {items}.",
            _EN: "The contract refers to clauses that are not in the file: {items}.",
        },
        Phrase.NO_SUCH_ANNEX: {
            _RU: "Договор ссылается на приложения, которых в файле нет: {items}.",
            _KZ: "Шарт файлда жоқ қосымшаларға сілтеме жасайды: {items}.",
            _EN: "The contract refers to annexes that are not in the file: {items}.",
        },
        Phrase.NO_SUCH_ARTICLE: {
            _RU: "В нашей копии законодательства на {date} этого нет: {items}. Проверьте номер. Возможно, "
            "такой статьи никогда не было, или она есть только в другой редакции.",
            _KZ: "Заңнаманың біздегі {date} күнгі көшірмесінде бұл жоқ: {items}. Нөмірін тексеріңіз. Мүмкін, "
            "мұндай бап ешқашан болмаған немесе тек басқа редакцияда бар.",
            _EN: "Our copy of the legislation does not have this for {date}: {items}. Check the number. The "
            "article may never have existed, or it is only in another edition.",
        },
    }
)

_WORK: Mapping[AgentId, Mapping[Language, str]] = MappingProxyType(
    {
        AgentId.ORCHESTRATOR: {_RU: "план работы", _KZ: "жұмыс жоспары", _EN: "the plan"},
        AgentId.LEGAL_RESEARCHER: {_RU: "поиск норм", _KZ: "нормаларды іздеу", _EN: "legal research"},
        AgentId.RETRIEVAL: {
            _RU: "поиск по законодательству",
            _KZ: "заңнамадан іздеу",
            _EN: "the search in the legislation",
        },
        AgentId.LEGAL_ANALYST: {_RU: "юридический анализ", _KZ: "құқықтық талдау", _EN: "the legal analysis"},
        AgentId.CONTRACT_REVIEWER: {
            _RU: "проверка пунктов договора",
            _KZ: "шарт тармақтарын тексеру",
            _EN: "the review of the clauses",
        },
        AgentId.COMPLIANCE: {
            _RU: "сравнение договора с законом",
            _KZ: "шартты заңмен салыстыру",
            _EN: "the comparison of the contract with the law",
        },
        AgentId.FACT_CHECKER: {
            _RU: "проверка утверждений",
            _KZ: "тұжырымдарды тексеру",
            _EN: "the check of the statements",
        },
        AgentId.RISK_ANALYST: {_RU: "оценка рисков", _KZ: "тәуекелдерді бағалау", _EN: "the risk rating"},
        AgentId.LEGAL_WRITER: {_RU: "текст отчёта", _KZ: "есеп мәтіні", _EN: "the text of the report"},
    }
)

_WHY: Mapping[Failure, Mapping[Language, str]] = MappingProxyType(
    {
        Failure.TIMEOUT: {_RU: "истекло время", _KZ: "уақыт бітті", _EN: "the time ran out"},
        Failure.RATE_LIMITED: {
            _RU: "сервис перегружен",
            _KZ: "сервис шамадан тыс жүктелген",
            _EN: "the service is overloaded",
        },
        Failure.UNAVAILABLE: {
            _RU: "сервис недоступен",
            _KZ: "сервис қолжетімсіз",
            _EN: "the service is not available",
        },
        Failure.INVALID_OUTPUT: {
            _RU: "модель не дала пригодного результата",
            _KZ: "модель жарамды нәтиже бермеді",
            _EN: "the model gave no usable result",
        },
        Failure.INVALID_INPUT: {
            _RU: "слишком большой объём данных",
            _KZ: "деректер көлемі тым үлкен",
            _EN: "there was too much data",
        },
        Failure.REFUSED: {
            _RU: "модель отказалась отвечать",
            _KZ: "модель жауап беруден бас тартты",
            _EN: "the model refused to answer",
        },
        Failure.PERMISSION_DENIED: {_RU: "нет разрешения", _KZ: "рұқсат жоқ", _EN: "no permission"},
        Failure.BUDGET_EXHAUSTED: {
            _RU: "достигнут лимит задачи",
            _KZ: "тапсырма шегіне жетті",
            _EN: "the limit of the task was reached",
        },
        Failure.CANCELLED: {_RU: "отменено", _KZ: "тоқтатылды", _EN: "cancelled"},
    }
)


_REJECTED: Mapping[Rejection, Mapping[Language, str]] = MappingProxyType(
    {
        Rejection.WRONG_TYPE: {
            _RU: "Это не PDF и не документ Word (.docx).",
            _KZ: "Бұл PDF те, Word (.docx) құжаты да емес.",
            _EN: "This is neither a PDF nor a Word document (.docx).",
        },
        Rejection.OLD_OR_LOCKED_WORD: {
            _RU: "Это старый формат Word (.doc) или документ с паролем. Сохраните его как .docx без пароля.",
            _KZ: "Бұл Word-тың ескі пішімі (.doc) немесе құпиясөзі бар құжат. Оны құпиясөзсіз .docx етіп "
            "сақтаңыз.",
            _EN: "This is the old Word format (.doc) or a document with a password. Save it as .docx without "
            "a password.",
        },
        Rejection.PASSWORD: {
            _RU: "Файл защищён паролем. Загрузите копию без пароля.",
            _KZ: "Файл құпиясөзбен қорғалған. Құпиясөзсіз көшірмесін жүктеңіз.",
            _EN: "The file is protected by a password. Upload a copy without one.",
        },
        Rejection.MACROS: {
            _RU: "В документе есть макросы. Сохраните его как .docx без макросов.",
            _KZ: "Құжатта макростар бар. Оны макроссыз .docx етіп сақтаңыз.",
            _EN: "The document contains macros. Save it as .docx without macros.",
        },
        Rejection.TOO_LARGE: {
            _RU: "Файл слишком большой.",
            _KZ: "Файл тым үлкен.",
            _EN: "The file is too large.",
        },
        Rejection.TOO_LONG: {
            _RU: "Договор слишком длинный для одной проверки, или файл читается слишком долго. "
            "Разделите его.",
            _KZ: "Шарт бір тексеру үшін тым ұзын немесе файл тым ұзақ оқылады. Оны бөліңіз.",
            _EN: "The contract is too long for one review, or the file takes too long to read. Split it.",
        },
        Rejection.BROKEN: {
            _RU: "Файл повреждён, прочитать его не удалось.",
            _KZ: "Файл бүлінген, оны оқу мүмкін болмады.",
            _EN: "The file is damaged and could not be read.",
        },
        Rejection.NO_TEXT: {
            _RU: "В файле нет текста, вероятно, это скан. Распознавания текста здесь нет: загрузите файл с "
            "текстом.",
            _KZ: "Файлда мәтін жоқ, бәлкім, бұл скан. Мұнда мәтінді тану жоқ: мәтіні бар файлды жүктеңіз.",
            _EN: "The file contains no text, so it is probably a scan. There is no text recognition here: "
            "upload a file with text.",
        },
        Rejection.GARBLED: {
            _RU: "Буквы в файле закодированы неправильно, и текст не читается. Загрузите документ Word или "
            "другой PDF.",
            _KZ: "Файлдағы әріптер дұрыс кодталмаған, мәтін оқылмайды. Word құжатын немесе басқа PDF "
            "жүктеңіз.",
            _EN: "The letters in the file are encoded wrongly, so the text cannot be read. Upload a Word "
            "document or another PDF.",
        },
        Rejection.TOO_MANY: {
            _RU: "Вы храните здесь слишком много договоров. Удалите те, что больше не нужны.",
            _KZ: "Мұнда сақтап отырған шарттарыңыз тым көп. Енді қажет еместерін жойыңыз.",
            _EN: "You keep too many contracts here. Delete those you no longer need.",
        },
        Rejection.DELETED: {
            _RU: "Документ удалён, поэтому проверить его нельзя. Загрузите его снова.",
            _KZ: "Құжат жойылған, сондықтан оны тексеру мүмкін емес. Оны қайта жүктеңіз.",
            _EN: "The document was deleted, so it cannot be reviewed. Upload it again.",
        },
    }
)


def why_rejected(rejection: Rejection, language: Language) -> str:
    return _REJECTED[rejection][language]


def say(phrase: Phrase, language: Language, **values: object) -> str:
    return _TEXTS[phrase][language].format(**values)


def name_of_work(agent: AgentId, language: Language) -> str:
    return _WORK[agent][language]


def reason(failure: Failure | None, language: Language) -> str:
    return _WHY[failure or Failure.INVALID_OUTPUT][language]
