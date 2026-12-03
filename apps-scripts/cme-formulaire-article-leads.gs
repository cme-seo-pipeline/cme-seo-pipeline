/**
 * CME — Leads Mini-formulaire integre aux articles -> Google Sheets
 * ============================================================
 * Recoit les leads du mini-formulaire interactif insere toutes les ~230
 * mots dans le corps des articles (wordpress-mu-plugins/cme-cta-progressifs.php,
 * chantier du 22/10/2026 -- remplace les anciens boutons CTA). Ecrit dans un
 * onglet dedie du MEME classeur que les leads des 3 anciens simulateurs
 * (cme-aides-leads.gs, cme-comparateur-leads.gs) et de l'espace client
 * (cme-espace-client-leads.gs) -- l'operateur garde un seul endroit a
 * surveiller pour tous les leads du site, au lieu d'en ajouter un nouveau.
 *
 * Ces leads arrivent AUSSI dans BigQuery (table leads_convertis, via
 * /wp-json/cme/v1/log-lead -> cme-tracking-conversion.php -> API Cloud Run)
 * -- ce script est un relais SUPPLEMENTAIRE, pas un remplacement : la copie
 * BigQuery reste la source de verite pour les tableaux de bord/analyses,
 * celle-ci est pour la surveillance au jour le jour par l'operateur.
 *
 * INSTALLATION :
 * 1. script.google.com -> Nouveau projet -> Coller ce code
 * 2. Deployer -> Nouveau deploiement -> Application Web
 *    Executer en tant que : Moi
 *    Qui a acces : Tout le monde
 * 3. Copier l'URL /exec generee
 * 4. La coller dans wordpress-mu-plugins/cme-tracking-conversion.php,
 *    constante CME_APPS_SCRIPT_LEADS_INLINE_URL (puis redeployer ce fichier
 *    en cPanel comme d'habitude -- cloudshell download, .bak horodate,
 *    upload, purge des 2 caches LiteSpeed)
 * ============================================================
 *
 * AJOUT DU 01/11/2026 (demande operateur) : recoit desormais AUSSI les leads
 * du nouveau mini-formulaire "avant d'appeler" (meme fichier PHP, memes
 * champs, voir cme-cta-progressifs.php et cme-tracking-conversion.php) --
 * decision operateur explicite : meme onglet, pas de nouveau Sheet. Pour
 * distinguer les deux dans l'onglet, une colonne "CTA" a ete ajoutee en fin
 * de ligne (reprend `tool` tel quel : 'contact-expert-inline' ou
 * 'appel-expert-inline') -- ajout en DERNIERE position pour rester
 * compatible avec les lignes deja ecrites (aucune migration necessaire).
 *
 * AJOUT DU 24/11/2026 (demande operateur) : le mini-formulaire
 * "contact-expert-inline" (variante 'contact' de cme-cta-progressifs.php
 * UNIQUEMENT -- pas la variante 'appel') passe de 2 a 6 champs (nom et
 * prenom, telephone, appartement ou maison, proprietaire ou locataire,
 * code postal, adresse e-mail). Email/Code Postal avaient deja leurs
 * colonnes (vides pour ce tool depuis la reduction du 24/10/2026, elles se
 * remplissent desormais a nouveau). Type de logement et Statut occupation
 * sont entierement nouveaux -- 2 colonnes ajoutees en TOUTE FIN de ligne
 * (meme convention que "CTA" ci-dessus : jamais au milieu, pour ne jamais
 * decaler les colonnes des lignes deja ecrites). Valeurs attendues :
 * 'appartement'/'maison' et 'proprietaire'/'locataire' -- vides pour toute
 * ligne qui ne vient pas de contact-expert-inline (appel-expert-inline,
 * appel-header-formulaire, contact-expert-formulaire), par construction.
 * ============================================================
 */

var SPREADSHEET_ID = '1LBgHQPioaT0buv9rev5egywRDtE8hKIFHFVwjNqw00o'; // meme classeur que les autres leads
var SHEET_NAME = 'Leads Formulaire Article';

var HEADERS = [
  'Date & Heure', 'Prenom', 'Telephone', 'Email', 'Code Postal',
  'Silo', 'Position dans l\'article', 'URL de l\'article', 'CTA',
  'Type de logement', 'Statut occupation',
  // Ajoute le 03/12/2026 : nouveau champ "creneau de rappel" du
  // mini-formulaire contact-expert-inline reduit a 4 champs/2 ecrans
  // (voir cme-cta-progressifs.php docblock). Les 2 colonnes precedentes
  // ("Type de logement"/"Statut occupation") restent dans l'entete pour
  // les lignes historiques deja ecrites -- simplement toujours vides
  // pour les nouveaux leads a partir de ce commit, meme logique que
  // Email/Code Postal apres la reduction du 24/10/2026.
  'Creneau de rappel'
];

function doGet(e) {
  if (e && e.parameter && e.parameter.payload) {
    try {
      var d = JSON.parse(decodeURIComponent(e.parameter.payload));
      ecrireSheet(d);
      return ContentService
        .createTextOutput(JSON.stringify({status: 'ok', rows: getSheet().getLastRow()}))
        .setMimeType(ContentService.MimeType.JSON);
    } catch (err) {
      return ContentService
        .createTextOutput(JSON.stringify({status: 'error', msg: err.toString()}))
        .setMimeType(ContentService.MimeType.JSON);
    }
  }
  return ContentService
    .createTextOutput('CME Leads Formulaire Article actif - ' + new Date().toLocaleString('fr-FR'))
    .setMimeType(ContentService.MimeType.TEXT);
}

function getSheet() {
  var ss = SpreadsheetApp.openById(SPREADSHEET_ID);
  var sheet = ss.getSheetByName(SHEET_NAME);
  if (!sheet) {
    sheet = ss.insertSheet(SHEET_NAME);
    appliquerEntetes(sheet);
  } else {
    var premiereCase = sheet.getRange(1, 1).getValue();
    if (!premiereCase || premiereCase.toString().trim() === '') {
      appliquerEntetes(sheet);
    } else {
      sheet.setFrozenRows(1);
    }
  }
  return sheet;
}

function appliquerEntetes(sheet) {
  var range = sheet.getRange(1, 1, 1, HEADERS.length);
  range.setValues([HEADERS]);
  range.setFontWeight('bold').setFontColor('#1e3a8a')
       .setBackground('#eff6ff').setHorizontalAlignment('center');
  sheet.setFrozenRows(1);
  sheet.setColumnWidth(4, 200);
  sheet.setColumnWidth(8, 320);
}

function ecrireSheet(d) {
  var sheet = getSheet();
  var details = {};
  try { details = JSON.parse(d.details || '{}'); } catch (e) { details = {}; }
  // AJOUT du 02/11/2026 (demande operateur -- necessaire pour un backfill
  // historique fidele de contact-expert-formulaire) : respecte d.timestamp
  // quand il est fourni et valide, au lieu de systematiquement dater la
  // ligne du moment ou Apps Script traite la requete. Le JS cote WordPress
  // (journaliser(), cme-tracking-conversion.php) renseigne deja ce champ
  // sur CHAQUE lead envoye depuis toujours -- jusqu'ici silencieusement
  // ignore ici. Retro-compatible : payload sans timestamp (ou invalide) ->
  // comportement inchange (new Date(), heure de traitement).
  var horodatage = new Date();
  if (d.timestamp) {
    var horodatageFourni = new Date(d.timestamp);
    if (!isNaN(horodatageFourni.getTime())) { horodatage = horodatageFourni; }
  }
  sheet.appendRow([
    horodatage,
    d.prenom || '', d.telephone || '', d.email || '', d.code_postal || '',
    details.silo || '', details.position || '', d.source_page || '',
    d.tool || '',
    d.type_logement || '', d.statut_occupation || '',
    d.creneau_rappel || ''
  ]);
}
