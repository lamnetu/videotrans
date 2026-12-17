import re

REPLACEMENTS = [
    (r"\bМенеджер\s+Stentions\b", "Manage Extensions"),
    (r"\bменеджек[-\s]?стеншин\b", "Manage Extensions"),
    (r"\bStentions\b", "Extensions"),
    (r"\bперевозчик\b", "Переводщик"),

    (r"\bPHP[-\s]?шторм\b", "PHPStorm"),
    (r"\bпешторн[оа]?\b", "PHPStorm"),
    (r"\bпечь\s*пешторм\b", "PHPStorm"),
    (r"\bPЧP\s*Консольный\b", "PHPStorm"),
    (r"\bПХП\s*Консольный\b", "PHPStorm"),
    (r"\bHPStorm\b", "PHPStorm"),
    (r"\bнапичь\b", "PHPStorm"),

    (r"\biMoind\.ru\b", "iMindRu"),
    (r"\bайма[-\s]?инт?р[уа]?\b", "iMindRu"),

    (r"\bвеб[-\s]?стородж\b", "веб-сторедж"),
    (r"\bвэпс\s*хранилище\b", "веб-хранилище"),
    (r"\bвэпстородж\b", "веб-сторедж"),
    (r"\bТоредж\b", "сторедж"),
    (r"\bстуродж\b", "сторедж"),
    (r"\bстородж\b", "сторедж"),

    (r"\bPHP\s+MSQL\b", "PHP, MySQL"),
    (r"\bмаис\s*Ку[эе]лл\b", "MySQL"),
    (r"\bмайскуэл\b", "MySQL"),
    (r"\bмай\s*скуэл\b", "MySQL"),
    (r"\bMSQL\b", "MySQL"),

    (r"\bапп\s+date\b", "apt update"),
    (r"\bHome\s+Versiach\b", "Home-версиях"),

    (r"\bГоулэнг\b", "GoLang"),
    (r"\bHolang\b", "GoLang"),
    (r"\bГолен[гк]е?\b", "GoLang"),
    (r"\bGoнки\b", "Go"),
    (r"\bГо[-\s]?Lank\b", "GoLang"),

    (r"\bCPHP\b", "PHP"),
    (r"\bПХП\b", "PHP"),
    (r"\bпичпи\b", "PHP"),
    (r"\bпичпий\b", "PHP"),
    (r"\bПРВП\b", "PHP"),

    (r"\bСемблере\b", "ассемблере"),
    (r"\bэмблер[ыа]?\b", "ассемблер"),

    (r"\bSimphone\b", "Symfony"),
    (r"\bSymфоне\b", "Symfony"),
    (r"\bсимфоне\b", "Symfony"),
    (r"\bсимфони\b", "Symfony"),

    (r"\bJavo\b", "Java"),
    (r"\bДжаво\b", "Java"),
    (r"\bДжаваскриптом\b", "JavaScript"),
    (r"\bДжаваскрипт\b", "JavaScript"),
    (r"\bджава\s*скрипт\b", "JavaScript"),

    (r"\bDoker\b", "Docker"),
    (r"\bДокер\b", "Docker"),
    (r"\bдокер[-\s]?композ\b", "docker-compose"),
    (r"\bдокер\s*компост\b", "docker-compose"),

    (r"\bLinox\b", "Linux"),
    (r"\bДжинкс\b", "Nginx"),
    (r"\bJinsk\b", "Nginx"),

    (r"\bРебит\b", "RabbitMQ"),
    (r"\bRebit\b", "RabbitMQ"),
    (r"\bRabbit\s*MQ\b", "RabbitMQ"),

    (r"\bПеркомпиляция\b", "Перекомпиляция"),
    (r"\bперекомпелировать\b", "перекомпилировать"),
    (r"\bкомпелировать\b", "компилировать"),

    (r"\bроутера\s*Link\b", "Router Link"),
    (r"\bроутер\s*Link\b", "Router Link"),

    (r"\bонпенсер(ы|а|ов)?\b", "OpenServer"),
    (r"\bопенсервер\b", "OpenServer"),

    (r"\bNode\.book\b", "ноутбук"),
    (r"\bнод\.?\s*бук\b", "ноутбук"),
    (r"\bмагнике\b", "мобильнике"),

    (r"\bВью\.?\s*джс\b", "Vue.js"),
    (r"\bВью\s*JS\b", "Vue.js"),
    (r"\bВью\b", "Vue.js"),

    (r"\bЗенд\s*Экспрессив[а-я]*\b", "Zend Expressive"),
    (r"\bЗенд\s*Экспресс\b", "Zend Expressive"),
    (r"\bЛаравел[ь]?\b", "Laravel"),
    (r"\bСлим\b", "Slim"),
    (r"\bДоктрина\b", "Doctrine"),
    (r"\bТвиг\b", "Twig"),
    (r"\bВагрант\b", "Vagrant"),
    (r"\bВиртуал\s*бокс\b", "VirtualBox"),

    (r"\bКорс\b", "CORS"),
    (r"\bКОРС\b", "CORS"),
    (r"\bапи\b", "API"),
    (r"\bэпи\s*джинкс\b", "API Nginx"),
    (r"\bапи\s*джинкс\b", "API Nginx"),
    (r"\bфронтенд\s*джинкс\b", "Frontend Nginx"),

    (r"\b[PР][ЧЧHHPР]{2}[-\s]?Шторм[а-я]*\b", "PHPStorm"),
    (r"\bPЧP[-\s]?Шторм[а-я]*\b", "PHPStorm"),
    (r"\bПХП[-\s]?Шторм[а-я]*\b", "PHPStorm"),
    (r"\bPHP[-\s]?Шторм[а-я]*\b", "PHPStorm"),
]

_COMPILED = [(re.compile(pat, re.IGNORECASE), repl) for pat, repl in REPLACEMENTS]


def fix_it_terms(text: str) -> str:
    if not text:
        return text
    for rx, repl in _COMPILED:
        text = rx.sub(repl, text)
    return text