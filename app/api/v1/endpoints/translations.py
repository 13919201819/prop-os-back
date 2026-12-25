from fastapi import APIRouter, Query, HTTPException, Request
from typing import Dict, Any, Optional
from pydantic import BaseModel

router = APIRouter()

# Comprehensive translations dictionary for UI keys across 9 languages
TRANSLATIONS: Dict[str, Dict[str, str]] = {
    "en": {
        "nav_dashboard": "Executive Command",
        "nav_documents": "Project Documents",
        "nav_inventory": "Flat Inventory & Pricing",
        "nav_leads": "Qualified Leads",
        "nav_bookings": "Site Visit Bookings",
        "nav_analytics": "Demand Intelligence",
        "nav_whatsapp": "WhatsApp Assistant",
        "nav_team": "Sales Team & Roles",
        "nav_widget": "Widget Branding & Embed",
        "btn_upgrade": "Upgrade Plan",
        "btn_add_project": "Add New Project",
        "workspace_builder": "Builder Workspace",
        "workspace_sales": "Sales Executive Portal",
        "workspace_super": "Super Admin Command",
        "workspace_buyer": "Buyer Showcase Experience",
        "tagline_sub": "Digital Sales Operating System",
        "search_placeholder": "Search projects, leads, or units...",
        "status_active": "Active",
        "status_available": "Available",
        "status_booked": "Booked",
        "status_sold": "Sold",
        "status_pending": "Pending",
        "lbl_language": "Language",
        "lbl_theme": "Theme",
        "lbl_total_projects": "Total Projects",
        "lbl_total_leads": "Total Leads",
        "lbl_total_revenue": "Total Sales Revenue",
        "lbl_site_visits": "Site Visit Appointments",
        "lbl_recent_leads": "Recent Qualified Leads",
        "lbl_project_catalog": "Real Estate Projects Catalog",
        "lbl_unit_inventory": "Flat Unit Inventory",
        "lbl_demand_analytics": "AI Demand Analytics & Conversion Insights",
        "btn_view_details": "View Details",
        "btn_export_csv": "Export CSV",
        "btn_schedule_visit": "Schedule Site Visit",
        "btn_contact_agent": "Contact AI Agent",
        "btn_save_changes": "Save Changes",
        "btn_cancel": "Cancel",
        "heading_dashboard": "Real Estate Sales Command Center",
        "subheading_dashboard": "AI-powered real estate automation, RAG intelligence, and lead management platform.",
        "btn_builder_login": "Builder Login",
        "btn_signup": "Sign Up",
        "btn_trial": "Start 14-Day Builder Trial",
        "btn_experience_buyer": "Experience Buyer AI Widget",
        "nav_features": "Features",
        "nav_capabilities": "Capabilities",
        "nav_command": "AI OS Command",
        "nav_solutions": "Solutions",
        "nav_pricing": "Pricing",
        "nav_contact": "Contact",
        "landing_tagline": "An AI Sales Operating System for Real Estate Developers",
        "landing_sub": "Answer buyer queries instantly from project PDF brochures, score hot buyer leads automatically, engage with 24×7 AI voice calls, and schedule site visits around the clock.",
        "heading_pricing": "Choose Your Builder Growth Plan",
        "subheading_pricing": "Predictable Developer SaaS Tiers",
        "plan_starter": "Starter Plan",
        "plan_growth": "Growth Plan",
        "plan_enterprise": "Enterprise Tier",
        "contact_title": "Talk to Our Enterprise Real Estate AI Team",
        "contact_sub": "Have questions about multi-tenant deployments, custom CRM integrations, or AI voice executive training? Our team is available 24×7.",
        "btn_send_inquiry": "Send Inquiry to Sales Team",
        "lbl_full_name": "Full Name",
        "lbl_work_email": "Work Email",
        "lbl_phone_number": "Phone Number",
        "lbl_company_name": "Developer / Company Name"
    },
    "ar": {
        "nav_dashboard": "قيادة التنفيذية",
        "nav_documents": "وثائق المشروع",
        "nav_inventory": "مخزون الشقق والأسعار",
        "nav_leads": "العملاء المحتملون المؤهلون",
        "nav_bookings": "حجوزات زيارة الموقع",
        "nav_analytics": "ذكاء الطلب",
        "nav_whatsapp": "مساعد واتساب",
        "nav_team": "فريق المبيعات والأدوار",
        "nav_widget": "علامة الأداة والتضمين",
        "btn_upgrade": "ترقية الخطة",
        "btn_add_project": "إضافة مشروع جديد",
        "workspace_builder": "مساحة عمل المطور",
        "workspace_sales": "بوابة تنفيذ المبيعات",
        "workspace_super": "قيادة المسؤول الفائق",
        "workspace_buyer": "تجربة عرض المشتري",
        "tagline_sub": "نظام تشغيل المبيعات الرقمية",
        "search_placeholder": "البحث في المشاريع والعملاء والشقق...",
        "status_active": "نشط",
        "status_available": "متاح",
        "status_booked": "محجوز",
        "status_sold": "مباع",
        "status_pending": "معلق",
        "lbl_language": "اللغة",
        "lbl_theme": "الظهر والنمط",
        "lbl_total_projects": "إجمالي المشاريع",
        "lbl_total_leads": "إجمالي العملاء",
        "lbl_total_revenue": "إجمالي إيرادات المبيعات",
        "lbl_site_visits": "مواعيد زيارات الموقع",
        "lbl_recent_leads": "العملاء الجدد المؤهلون",
        "lbl_project_catalog": "كتالوج المشاريع العقارية",
        "lbl_unit_inventory": "مخزون الوحدات السكنية",
        "lbl_demand_analytics": "تحليلات الطلب بالذكاء الاصطناعي",
        "btn_view_details": "عرض التفاصيل",
        "btn_export_csv": "تصدير ملف CSV",
        "btn_schedule_visit": "جدولة زيارة الموقع",
        "btn_contact_agent": "التواصل مع المساعد الذكي",
        "btn_save_changes": "حفظ التغييرات",
        "btn_cancel": "إلغاء",
        "heading_dashboard": "مركز قيادة المبيعات العقارية",
        "subheading_dashboard": "منصة أتمتة العقارات بالذكاء الاصطناعي وذكاء RAG وإدارة العملاء المحتملين."
    },
    "zh": {
        "nav_dashboard": "执行指挥中心",
        "nav_documents": "项目文档",
        "nav_inventory": "公寓房源与价格",
        "nav_leads": "优质意向客户",
        "nav_bookings": "实地看房预约",
        "nav_analytics": "市场需求智能分析",
        "nav_whatsapp": "WhatsApp 智能助手",
        "nav_team": "销售团队与角色",
        "nav_widget": "组件品牌与嵌入",
        "btn_upgrade": "升级套餐",
        "btn_add_project": "添加新项目",
        "workspace_builder": "开发商工作区",
        "workspace_sales": "销售顾问门户",
        "workspace_super": "超级管理员控制台",
        "workspace_buyer": "买家项目展示中心",
        "tagline_sub": "数字房地产销售操作系统",
        "search_placeholder": "搜索项目、客户或房源...",
        "status_active": "活跃",
        "status_available": "可售",
        "status_booked": "已预订",
        "status_sold": "已售出",
        "status_pending": "处理中",
        "lbl_language": "语言",
        "lbl_theme": "界面主题",
        "lbl_total_projects": "项目总数",
        "lbl_total_leads": "意向客户总数",
        "lbl_total_revenue": "销售总收入",
        "lbl_site_visits": "看房预约列表",
        "lbl_recent_leads": "最新意向客户",
        "lbl_project_catalog": "地产项目目录",
        "lbl_unit_inventory": "公寓房源列表",
        "lbl_demand_analytics": "AI 需求分析与转化洞察",
        "btn_view_details": "查看详情",
        "btn_export_csv": "导出 CSV",
        "btn_schedule_visit": "预约看房",
        "btn_contact_agent": "联系 AI 助手",
        "btn_save_changes": "保存修改",
        "btn_cancel": "取消",
        "heading_dashboard": "房地产销售指挥中心",
        "subheading_dashboard": "基于人工智能与 RAG 检索的自动化房产销售与客户管理平台。"
    },
    "ja": {
        "nav_dashboard": "エグゼクティブ・コマンド",
        "nav_documents": "プロジェクト文書",
        "nav_inventory": "物件在庫与価格",
        "nav_leads": "見込み顧客リスト",
        "nav_bookings": "現地見学予約",
        "nav_analytics": "需要インテリジェンス",
        "nav_whatsapp": "WhatsApp アシスタント",
        "nav_team": "営業チーム与役割",
        "nav_widget": "ウィジェット設定与埋め込み",
        "btn_upgrade": "プランをアップグレード",
        "btn_add_project": "新規プロジェクト追加",
        "workspace_builder": "デベロッパー・ワークスペース",
        "workspace_sales": "営業担当ポータル",
        "workspace_super": "スーパー管理者コマンド",
        "workspace_buyer": "購入者ショーケース",
        "tagline_sub": "デジタル不動産販売オペレーティングシステム",
        "search_placeholder": "プロジェクト、顧客、物件を検索...",
        "status_active": "有効",
        "status_available": "販売中",
        "status_booked": "予約済み",
        "status_sold": "完売",
        "status_pending": "保留中",
        "lbl_language": "言語",
        "lbl_theme": "テーマ",
        "lbl_total_projects": "総プロジェクト数",
        "lbl_total_leads": "総リード数",
        "lbl_total_revenue": "総売上高",
        "lbl_site_visits": "現地見学予約",
        "lbl_recent_leads": "最新の見込み顧客",
        "lbl_project_catalog": "不動産プロジェクトカタログ",
        "lbl_unit_inventory": "物件ユニット在庫",
        "lbl_demand_analytics": "AI需要分析与コンバージョンインサイト",
        "btn_view_details": "詳細を見る",
        "btn_export_csv": "CSVエクスポート",
        "btn_schedule_visit": "見学を予約する",
        "btn_contact_agent": "AIアシスタントに相談",
        "btn_save_changes": "変更を保存",
        "btn_cancel": "キャンセル",
        "heading_dashboard": "不動産販売コマンドセンター",
        "subheading_dashboard": "AI搭載の不動産自動化、RAGインテリジェンス、リード管理プラットフォーム。"
    },
    "ru": {
        "nav_dashboard": "Командный центр",
        "nav_documents": "Документы проектов",
        "nav_inventory": "Каталог квартир и цены",
        "nav_leads": "Квалифицированные лиды",
        "nav_bookings": "Записи на просмотр",
        "nav_analytics": "Аналитика спроса",
        "nav_whatsapp": "WhatsApp ассистент",
        "nav_team": "Команда продаж и роли",
        "nav_widget": "Настройка виджета",
        "btn_upgrade": "Улучшить тариф",
        "btn_add_project": "Добавить проект",
        "workspace_builder": "Кабинет застройщика",
        "workspace_sales": "Портал менеджера по продажам",
        "workspace_super": "Панель суперадминистратора",
        "workspace_buyer": "Витрина для покупателей",
        "tagline_sub": "Операционная система цифровых продаж недвижимости",
        "search_placeholder": "Поиск проектов, лидов или квартир...",
        "status_active": "Активен",
        "status_available": "Доступно",
        "status_booked": "Забронировано",
        "status_sold": "Продано",
        "status_pending": "В ожидании",
        "lbl_language": "Язык",
        "lbl_theme": "Тема оформления",
        "lbl_total_projects": "Всего проектов",
        "lbl_total_leads": "Всего лидов",
        "lbl_total_revenue": "Общая выручка от продаж",
        "lbl_site_visits": "Записи на просмотр объектов",
        "lbl_recent_leads": "Новые квалифицированные лиды",
        "lbl_project_catalog": "Каталог объектов недвижимости",
        "lbl_unit_inventory": "Реестр доступных квартир",
        "lbl_demand_analytics": "ИИ-аналитика спроса и конверсий",
        "btn_view_details": "Просмотреть детали",
        "btn_export_csv": "Экспорт в CSV",
        "btn_schedule_visit": "Записаться на просмотр",
        "btn_contact_agent": "Связаться с ИИ-помощником",
        "btn_save_changes": "Сохранить изменения",
        "btn_cancel": "Отмена",
        "heading_dashboard": "Командный центр продаж недвижимости",
        "subheading_dashboard": "Платформа автоматизации продаж недвижимости на базе ИИ и RAG-технологий."
    },
    "es": {
        "nav_dashboard": "Comando Ejecutivo",
        "nav_documents": "Documentos del Proyecto",
        "nav_inventory": "Inventario de Pisos y Precios",
        "nav_leads": "Prospectos Cualificados",
        "nav_bookings": "Reservas de Visita",
        "nav_analytics": "Inteligencia de Demanda",
        "nav_whatsapp": "Asistente de WhatsApp",
        "nav_team": "Equipo de Ventas y Roles",
        "nav_widget": "Personalización del Widget",
        "btn_upgrade": "Mejorar Plan",
        "btn_add_project": "Agregar Proyecto",
        "workspace_builder": "Espacio del Promotor",
        "workspace_sales": "Portal de Ejecutivos de Ventas",
        "workspace_super": "Comando Super Admin",
        "workspace_buyer": "Experiencia del Comprador",
        "tagline_sub": "Sistema Operativo de Ventas Digitales",
        "search_placeholder": "Buscar proyectos, clientes o viviendas...",
        "status_active": "Activo",
        "status_available": "Disponible",
        "status_booked": "Reservado",
        "status_sold": "Vendido",
        "status_pending": "Pendiente",
        "lbl_language": "Idioma",
        "lbl_theme": "Tema",
        "lbl_total_projects": "Proyectos Totales",
        "lbl_total_leads": "Prospectos Totales",
        "lbl_total_revenue": "Ingresos Totales por Ventas",
        "lbl_site_visits": "Citas de Visita",
        "lbl_recent_leads": "Prospectos Recientes",
        "lbl_project_catalog": "Catálogo de Proyectos Inmobiliarios",
        "lbl_unit_inventory": "Inventario de Unidades",
        "lbl_demand_analytics": "Analítica de Demanda con IA",
        "btn_view_details": "Ver Detalles",
        "btn_export_csv": "Exportar CSV",
        "btn_schedule_visit": "Programar Visita",
        "btn_contact_agent": "Contactar Asistente IA",
        "btn_save_changes": "Guardar Cambios",
        "btn_cancel": "Cancelar",
        "heading_dashboard": "Centro de Control de Ventas Inmobiliarias",
        "subheading_dashboard": "Plataforma de automatización inmobiliaria impulsada por IA e inteligencia RAG."
    },
    "fr": {
        "nav_dashboard": "Commandement Exécutif",
        "nav_documents": "Documents du Projet",
        "nav_inventory": "Inventaire & Prix des Appartements",
        "nav_leads": "Prospects Qualifiés",
        "nav_bookings": "Réservations de Visites",
        "nav_analytics": "Intelligence de la Demande",
        "nav_whatsapp": "Assistant WhatsApp",
        "nav_team": "Équipe commerciale & Rôles",
        "nav_widget": "Personnalisation du Widget",
        "btn_upgrade": "Changer de Forfait",
        "btn_add_project": "Ajouter un Projet",
        "workspace_builder": "Espace Promoteur",
        "workspace_sales": "Portail Commercial",
        "workspace_super": "Commandement Super Admin",
        "workspace_buyer": "Vitrine Acheteur",
        "tagline_sub": "Système d'Exploitation des Ventes Digitales",
        "search_placeholder": "Rechercher projets, prospects ou appartements...",
        "status_active": "Actif",
        "status_available": "Disponible",
        "status_booked": "Réservé",
        "status_sold": "Vendu",
        "status_pending": "En attente",
        "lbl_language": "Langue",
        "lbl_theme": "Thème",
        "lbl_total_projects": "Total Projets",
        "lbl_total_leads": "Total Prospects",
        "lbl_total_revenue": "Chiffre d'Affaires Total",
        "lbl_site_visits": "Rendez-vous de Visites",
        "lbl_recent_leads": "Prospects Récents",
        "lbl_project_catalog": "Catalogue de Projets Immobiliers",
        "lbl_unit_inventory": "Inventaire des Logements",
        "lbl_demand_analytics": "Analytique de la Demande IA",
        "btn_view_details": "Voir les Détails",
        "btn_export_csv": "Exporter CSV",
        "btn_schedule_visit": "Planifier une Visite",
        "btn_contact_agent": "Contacter l'Agent IA",
        "btn_save_changes": "Enregistrer",
        "btn_cancel": "Annuler",
        "heading_dashboard": "Centre de Commandement des Ventes Immobilières",
        "subheading_dashboard": "Plateforme d'automatisation immobilière alimentée par l'IA et l'intelligence RAG."
    },
    "de": {
        "nav_dashboard": "Executive Command",
        "nav_documents": "Projekt-Dokumente",
        "nav_inventory": "Wohnungsbestand & Preise",
        "nav_leads": "Qualifizierte Leads",
        "nav_bookings": "Besichtigungstermine",
        "nav_analytics": "Nachfrage-Intelligenz",
        "nav_whatsapp": "WhatsApp-Assistent",
        "nav_team": "Vertriebsteam & Rollen",
        "nav_widget": "Widget-Branding & Einbettung",
        "btn_upgrade": "Tarif Upgraden",
        "btn_add_project": "Neues Projekt Hinzufügen",
        "workspace_builder": "Bauträger-Arbeitsbereich",
        "workspace_sales": "Vertriebsportal",
        "workspace_super": "Super-Admin-Zentrale",
        "workspace_buyer": "Käufer-Präsentation",
        "tagline_sub": "Digitales Vertriebs-Betriebssystem für Immobilien",
        "search_placeholder": "Projekte, Leads oder Einheiten suchen...",
        "status_active": "Aktiv",
        "status_available": "Verfügbar",
        "status_booked": "Reserviert",
        "status_sold": "Verkauft",
        "status_pending": "Ausstehend",
        "lbl_language": "Sprache",
        "lbl_theme": "Design",
        "lbl_total_projects": "Gesamtprojekte",
        "lbl_total_leads": "Gesamtleads",
        "lbl_total_revenue": "Gesamter Vertriebsumsatz",
        "lbl_site_visits": "Besichtigungstermine",
        "lbl_recent_leads": "Neueste Qualifizierte Leads",
        "lbl_project_catalog": "Immobilienprojekt-Katalog",
        "lbl_unit_inventory": "Wohnungseinheiten-Bestand",
        "lbl_demand_analytics": "KI-Nachfrageanalysen & Konvertierungs-Insights",
        "btn_view_details": "Details Anzeigen",
        "btn_export_csv": "CSV Exportieren",
        "btn_schedule_visit": "Besichtigung Buchen",
        "btn_contact_agent": "KI-Assistent Kontaktieren",
        "btn_save_changes": "Änderungen Speichern",
        "btn_cancel": "Abbrechen",
        "heading_dashboard": "Immobilien-Vertriebszentrale",
        "subheading_dashboard": "KI-gestützte Immobilienautomatisierung und RAG-Plattform."
    },
    "hi": {
        "nav_dashboard": "कार्यकारी कमांड सेंटर",
        "nav_documents": "प्रोजेक्ट दस्तावेज",
        "nav_inventory": "फ्लैट सूची एवं कीमतें",
        "nav_leads": "योग्य लीड्स",
        "nav_bookings": "साइट विजिट बुकिंग",
        "nav_analytics": "मांग इंटेलिजेंस",
        "nav_whatsapp": "व्हाट्सएप सहायक",
        "nav_team": "बिक्री टीम और भूमिकाएं",
        "nav_widget": "विजेट ब्रांडिंग और एम्बेड",
        "btn_upgrade": "अपग्रेड प्लान",
        "btn_add_project": "नया प्रोजेक्ट जोड़ें",
        "workspace_builder": "बिल्डर वर्कस्पेस",
        "workspace_sales": "सेल एग्जीक्यूटिव पोर्टल",
        "workspace_super": "सुपर एडमिन कमांड",
        "workspace_buyer": "बायर्स शोकेस अनुभव",
        "tagline_sub": "डिजिटल रियल एस्टेट सेल्स ऑपरेटिंग सिस्टम",
        "search_placeholder": "प्रोजेक्ट्स, लीड्स या फ्लैट्स खोजें...",
        "status_active": "सक्रिय",
        "status_available": "उपलब्ध",
        "status_booked": "बुक किया गया",
        "status_sold": "बिक चुका है",
        "status_pending": "लंबित",
        "lbl_language": "भाषा",
        "lbl_theme": "थीम",
        "lbl_total_projects": "कुल प्रोजेक्ट्स",
        "lbl_total_leads": "कुल लीड्स",
        "lbl_total_revenue": "कुल बिक्री राजस्व",
        "lbl_site_visits": "साइट विजिट अपॉइंटमेंट्स",
        "lbl_recent_leads": "हाल ही के योग्य लीड्स",
        "lbl_project_catalog": "रियल एस्टेट प्रोजेक्ट्स कैटलॉग",
        "lbl_unit_inventory": "फ्लैट यूनिट्स इन्वेंटरी",
        "lbl_demand_analytics": "AI डिमांड एनालिटिक्स और रूपांतरण अंतर्दृष्टि",
        "btn_view_details": "विवरण देखें",
        "btn_export_csv": "CSV निर्यात करें",
        "btn_schedule_visit": "साइट विजिट शेड्यूलिंग",
        "btn_contact_agent": "AI सहायक से संपर्क करें",
        "btn_save_changes": "बदलाव सहेजें",
        "btn_cancel": "रद्द करें",
        "heading_dashboard": "रियल एस्टेट सेल्स कमांड सेंटर",
        "subheading_dashboard": "एआई-संचालित रियल एस्टेट ऑटोमेशन, RAG इंटेलिजेंस और लीड मैनेजमेंट प्लेटफॉर्म।"
    }
}

class TranslateTextRequest(BaseModel):
    text: str
    target_lang: str = "en"
    source_lang: Optional[str] = "en"

@router.get("", summary="Get translation dictionary for language")
@router.get("/", summary="Get translation dictionary for language")
def get_translations(lang: str = Query("en", description="Target language code (en, ar, zh, ja, ru, es, fr, de, hi)")):
    """
    Returns full UI translation dictionary for requested language code.
    Fallback to English ('en') if language is not supported.
    """
    clean_lang = lang.lower().strip()
    if clean_lang not in TRANSLATIONS:
        clean_lang = "en"
    
    return {
        "status": "success",
        "lang": clean_lang,
        "translations": TRANSLATIONS.get(clean_lang, TRANSLATIONS["en"])
    }

@router.post("/translate", summary="Translate text payload dynamically")
def translate_text(payload: TranslateTextRequest):
    """
    Dynamic endpoint to translate custom text payloads based on target language code.
    """
    target = payload.target_lang.lower().strip()
    text = payload.text.strip()

    # Rule: Keep brand names / logos strictly unchanged ("PropSales", "PropOS")
    if text.lower() in ["propsales", "propos", "propsales ai", "propsales ai os"]:
        return {"original": text, "translated": text, "target_lang": target, "logo_preserved": True}

    # Match in translation dictionary if text exists as key or value
    dict_match = None
    if target in TRANSLATIONS:
        # Check direct key match
        if text in TRANSLATIONS["en"]:
            dict_match = TRANSLATIONS[target].get(text)

    return {
        "original": text,
        "translated": dict_match or text,
        "target_lang": target
    }

COUNTRY_LANG_MAP = {
    # Arabic
    "SA": "ar", "AE": "ar", "EG": "ar", "QA": "ar", "KW": "ar", "OM": "ar", "BH": "ar",
    "JO": "ar", "LB": "ar", "IQ": "ar", "LY": "ar", "MA": "ar", "TN": "ar", "DZ": "ar",
    # Mandarin Chinese
    "CN": "zh", "TW": "zh", "HK": "zh", "MO": "zh",
    # Japanese
    "JP": "ja",
    # Russian
    "RU": "ru", "BY": "ru", "KZ": "ru", "AM": "ru", "KG": "ru", "UZ": "ru",
    # Spanish
    "ES": "es", "MX": "es", "AR": "es", "CO": "es", "CL": "es", "PE": "es", "VE": "es",
    # French
    "FR": "fr", "BE": "fr", "CH": "fr", "MC": "fr", "LU": "fr", "SN": "fr", "CI": "fr",
    # German
    "DE": "de", "AT": "de", "LI": "de",
    # Hindi
    "IN": "hi",
    # English
    "US": "en", "GB": "en", "CA": "en", "AU": "en", "NZ": "en", "IE": "en", "ZA": "en", "SG": "en"
}

COUNTRY_NAMES = {
    "SA": "Saudi Arabia", "AE": "United Arab Emirates", "EG": "Egypt", "QA": "Qatar",
    "KW": "Kuwait", "OM": "Oman", "BH": "Bahrain", "CN": "China", "TW": "Taiwan",
    "HK": "Hong Kong", "JP": "Japan", "RU": "Russia", "ES": "Spain", "MX": "Mexico",
    "FR": "France", "DE": "Germany", "IN": "India", "US": "United States", "GB": "United Kingdom"
}

@router.get("/detect-geo", summary="Detect client country and suggested language code")
def detect_geo(request: Request):
    """
    Auto-detects country from request headers (Cloudflare, Proxy headers, Accept-Language)
    and returns suggested language code and country details.
    """
    country_code = (
        request.headers.get("cf-ipcountry") or
        request.headers.get("x-country-code") or
        "US"
    ).upper().strip()

    accept_lang = request.headers.get("accept-language", "").lower()
    detected_lang = COUNTRY_LANG_MAP.get(country_code, "en")

    # Fallback to accept-language header if country map defaults to en
    if detected_lang == "en" and accept_lang:
        for lang_prefix in ["ar", "zh", "ja", "ru", "es", "fr", "de", "hi"]:
            if lang_prefix in accept_lang:
                detected_lang = lang_prefix
                break

    return {
        "status": "success",
        "country_code": country_code,
        "country_name": COUNTRY_NAMES.get(country_code, country_code),
        "detected_lang": detected_lang,
        "supported_languages": ["en", "ar", "zh", "ja", "ru", "es", "fr", "de", "hi"]
    }

