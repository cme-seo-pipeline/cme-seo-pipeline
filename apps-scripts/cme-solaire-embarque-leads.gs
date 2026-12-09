/**
 * CME — Leads Simulateur SOLAIRE EMBARQUE (articles) -> Google Sheets
 * ============================================================
 * Fichier DEDIE, projet Apps Script DEDIE (09/12/2026, demande operateur
 * explicite -- voir CLAUDE.md "Leads dupliques + completion Sheets
 * manquante a l'etape 2") : le simulateur solaire embarque dans les
 * articles (cme-cta-progressifs.php, creerSimulateurSolaire(), 3 ecrans :
 * profil/consommation/estimation) a SON PROPRE fichier/projet/onglet --
 * exactement le meme principe que "CME Leads Comparateur" (deja en place
 * pour le comparateur gaz/electricite, deployee le 07/12/2026) : jamais
 * partager un fichier avec un autre mecanisme de leads, meme classeur
 * Google Sheets, jamais le meme projet Apps Script ni le meme onglet.
 *
 * Root cause de la version precedente (abandonnee) : ce mecanisme avait
 * d'abord ete ajoute dans apps-scripts/cme-formulaire-article-leads.gs
 * (onglet partage "Leads Formulaire Article", 4 autres outils + Pro) --
 * perte de donnees constatee en prod (page 2 jamais completee, lignes
 * dupliquees). Cause exacte non confirmee avec certitude, mais la
 * discipline de ce projet (voir le meme precedent documente le 07/12/2026
 * pour le comparateur -- NE JAMAIS ajouter un fichier a un projet Apps
 * Script qui sert deja un autre mecanisme) impose de toute facon cette
 * separation -- corrige en consequence, cette version remplace l'ancienne.
 *
 * INSTALLATION (projet Apps Script NEUF, distinct de tous les autres) :
 * 1. script.google.com -> Nouveau projet -> Coller ce code -> Ctrl+S
 * 2. Deployer -> Nouveau deploiement -> Application Web
 *    Executer en tant que : Moi
 *    Qui a acces : Tout le monde
 * 3. Copier l'URL /exec generee
 * 4. La coller dans wordpress-mu-plugins/cme-tracking-conversion.php,
 *    constante CME_APPS_SCRIPT_LEADS_SOLAIRE_URL (puis redeployer ce
 *    fichier en cPanel comme d'habitude)
 *
 * REINSTALLATION (mise a jour de ce fichier, URL /exec deja existante) :
 * script.google.com -> Ctrl+A -> Supprimer -> Coller -> Ctrl+S
 * Deployer -> Gerer les deploiements -> crayon -> Nouvelle version -> Deployer
 * (l'URL /exec reste inchangee, aucune action cote PHP necessaire)
 * ============================================================
 */

var SPREADSHEET_ID = '1LBgHQPioaT0buv9rev5egywRDtE8hKIFHFVwjNqw00o'; // meme classeur que les autres leads
var SHEET_NAME = 'Leads Simulateur Solaire Embarque';

var HEADERS = [
  'Date & Heure', 'Prenom', 'Telephone', 'Code Postal',
  'URL de l\'article',
  'Logement', 'Surface toiture (m2)', 'Orientation',
  'Facture mensuelle (EUR)', 'Personnes foyer', 'Chauffage',
  'Puissance estimee (kWc)', 'Production estimee (kWh/an)',
  'Economie estimee (EUR/an)', 'Retour investissement (ans)',
  // Cle technique de recherche pour la mise a jour de l'etape 2 (JAMAIS
  // affichee au visiteur, generee cote JS) -- toujours le DERNIER header,
  // ecrite des l'etape 1, ne change jamais ensuite.
  'ID technique'
];

function doGet(e) {
  if (e && e.parameter && e.parameter.payload) {
    try {
      var d = JSON.parse(decodeURIComponent(e.parameter.payload));
      if (d.action === 'update' && d.lead_id) {
        mettreAJourLigne(d);
      } else {
        ecrireLigne(d);
      }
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
    .createTextOutput('CME Leads Simulateur Solaire Embarque actif - ' + new Date().toLocaleString('fr-FR'))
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
  sheet.setColumnWidth(5, 320);
}

// Ecrit la ligne de l'etape 1 (profil + coordonnees). Les 7 colonnes de
// consommation/estimation restent vides -- remplies par mettreAJourLigne()
// a l'etape 2, retrouvees via la cle technique en derniere colonne.
function ecrireLigne(d) {
  var sheet = getSheet();
  var details = {};
  try { details = JSON.parse(d.details || '{}'); } catch (e) { details = {}; }
  sheet.appendRow([
    new Date(),
    d.prenom || '', d.telephone || '', d.code_postal || '',
    d.source_page || '',
    details.logement || '', details.surface_toiture || '', details.orientation || '',
    '', '', '',
    '', '', '', '',
    d.lead_id || ''
  ]);
}

// Retrouve, dans les 500 dernieres lignes, celle dont la colonne "ID
// technique" vaut leadId -- le delai reel entre etape 1 et etape 2 d'un
// meme visiteur se compte en secondes/minutes, jamais des centaines de
// leads plus tard.
function trouverLigneParLeadId(sheet, leadId, limite) {
  var derniereLigne = sheet.getLastRow();
  if (derniereLigne < 2) { return null; }
  var idxColonneId = HEADERS.length;
  var premiereLigneScan = Math.max(2, derniereLigne - (limite - 1));
  var nbLignes = derniereLigne - premiereLigneScan + 1;
  var colonneId = sheet.getRange(premiereLigneScan, idxColonneId, nbLignes, 1).getValues();
  for (var i = colonneId.length - 1; i >= 0; i--) {
    if (colonneId[i][0] === leadId) { return premiereLigneScan + i; }
  }
  return null; // introuvable -- fail-safe silencieux
}

// Complete la ligne deja ecrite par ecrireLigne() a l'etape 1, retrouvee
// par son "ID technique" -- jamais une nouvelle ligne.
function mettreAJourLigne(d) {
  var sheet = getSheet();
  var ligne = trouverLigneParLeadId(sheet, d.lead_id, 500);
  if (!ligne) { return; }
  var details = {};
  try { details = JSON.parse(d.details || '{}'); } catch (e) { details = {}; }
  var idxFacture = HEADERS.indexOf('Facture mensuelle (EUR)') + 1;
  sheet.getRange(ligne, idxFacture, 1, 6).setValues([[
    details.facture_mensuelle || '', details.personnes || '', details.chauffage || '',
    details.puissance_kwc || '', details.production_kwh_an || '', details.economie_eur_an || ''
  ]]);
  var idxRetour = HEADERS.indexOf('Retour investissement (ans)') + 1;
  sheet.getRange(ligne, idxRetour).setValue(details.retour_investissement_ans || '');
}
