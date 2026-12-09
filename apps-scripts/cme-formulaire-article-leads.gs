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
 *
 * AJOUT DU 09/12/2026 (demande operateur explicite, simulateur solaire
 * embarque -- voir CLAUDE.md "Simulateur solaire embarque -- completion
 * page 2") : le lead solaire (tool='simulateur-solaire-lead') est capture
 * en 2 temps -- une premiere ligne a la fin de l'etape 1 (profil +
 * coordonnees), PUIS une MISE A JOUR de cette meme ligne a la fin de
 * l'etape 2 (consommation + estimation), plutot qu'une 2e ligne distincte.
 * Cote BigQuery, cette 2e etape n'est PAS relayee (voir
 * cme-tracking-conversion.php, cme_relayer_log_lead() : `action==='update'`
 * saute l'appel Cloud Run -- une vraie mise a jour de la ligne BigQuery
 * deja inseree quelques secondes/minutes plus tot se heurterait a la
 * limitation "streaming buffer" de BigQuery, qui refuse tout DML
 * UPDATE/DELETE sur une ligne recemment inseree par flux -- BigQuery garde
 * donc uniquement la ligne de l'etape 1 pour cet outil). Cote Sheets, en
 * revanche, aucune limitation de ce type -- la mise a jour en place
 * fonctionne de maniere fiable et immediate (voir mettreAJourLigneSolaire()
 * plus bas), d'ou le choix de faire porter l'effort de "completion" ici.
 * 8 nouvelles colonnes en TOUTE FIN de ligne (meme convention que les
 * ajouts precedents) : 7 colonnes de donnees solaire (vides pour tout
 * autre outil, par construction) + 1 colonne technique "ID technique
 * (solaire)" qui sert de cle d'appariement entre les 2 envois d'un meme
 * visiteur (genere cote JS, cme-cta-progressifs.php, jamais affiche au
 * visiteur) -- NE JAMAIS MODIFIER CETTE COLONNE A LA MAIN, la mise a jour
 * de l'etape 2 ne retrouverait plus la bonne ligne.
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
  'Creneau de rappel',
  // Ajoute le 09/12/2026 (simulateur solaire, voir docblock) -- les 7
  // premieres restent vides a l'ecriture initiale (etape 1), remplies
  // uniquement par mettreAJourLigneSolaire() a l'etape 2. La derniere
  // ("ID technique (solaire)") est ecrite des l'etape 1 et ne change
  // jamais ensuite -- c'est la cle de recherche de la mise a jour.
  'Facture mensuelle (solaire)', 'Personnes foyer (solaire)', 'Chauffage (solaire)',
  'Puissance estimee (kWc)', 'Production estimee (kWh/an)',
  'Economie estimee (EUR/an)', 'Retour investissement (ans)',
  'ID technique (solaire)'
];

function doGet(e) {
  if (e && e.parameter && e.parameter.payload) {
    try {
      var d = JSON.parse(decodeURIComponent(e.parameter.payload));
      // 09/12/2026 : 'action'==='update' (uniquement envoye par le
      // simulateur solaire a la fin de l'etape 2, voir docblock) complete
      // la ligne deja ecrite a l'etape 1 au lieu d'en ajouter une nouvelle.
      if (d.action === 'update' && d.lead_id) {
        mettreAJourLigneSolaire(d);
      } else {
        ecrireSheet(d);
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
    d.creneau_rappel || '',
    // 7 colonnes solaire : vides a l'ecriture initiale, remplies plus
    // tard par mettreAJourLigneSolaire() -- sauf pour la toute derniere
    // (ID technique), ecrite des maintenant pour permettre cette mise a
    // jour future.
    '', '', '', '', '', '', '',
    d.lead_id || ''
  ]);
}

// 09/12/2026 (simulateur solaire embarque, voir docblock en tete de
// fichier) : complete la ligne deja ecrite par ecrireSheet() a l'etape 1,
// retrouvee par sa valeur d'"ID technique (solaire)" (derniere colonne de
// HEADERS) -- jamais une nouvelle ligne. Les donnees de consommation/
// estimation arrivent dans `d.details` (meme cle JSON que `ecrireSheet()`
// lit deja pour `silo`/`position`, voir envoyerLeadSolaire() cote JS).
function mettreAJourLigneSolaire(d) {
  var sheet = getSheet();
  var derniereLigne = sheet.getLastRow();
  if (derniereLigne < 2) { return; } // aucune ligne de donnees a completer
  var idxColonneId = HEADERS.length; // "ID technique (solaire)" est toujours le DERNIER header
  // Scan borne aux 500 dernieres lignes (perf) -- largement suffisant, le
  // delai reel entre etape 1 et etape 2 d'un meme visiteur se compte en
  // secondes/minutes, jamais des centaines de leads plus tard.
  var premiereLigneScan = Math.max(2, derniereLigne - 499);
  var nbLignes = derniereLigne - premiereLigneScan + 1;
  var colonneId = sheet.getRange(premiereLigneScan, idxColonneId, nbLignes, 1).getValues();
  var details = {};
  try { details = JSON.parse(d.details || '{}'); } catch (e) { details = {}; }
  for (var i = colonneId.length - 1; i >= 0; i--) { // du plus recent au plus ancien
    if (colonneId[i][0] === d.lead_id) {
      var ligne = premiereLigneScan + i;
      var idxFacture = HEADERS.indexOf('Facture mensuelle (solaire)') + 1;
      sheet.getRange(ligne, idxFacture, 1, 6).setValues([[
        details.facture_mensuelle || '', details.personnes || '', details.chauffage || '',
        details.puissance_kwc || '', details.production_kwh_an || '', details.economie_eur_an || ''
      ]]);
      var idxRetour = HEADERS.indexOf('Retour investissement (ans)') + 1;
      sheet.getRange(ligne, idxRetour).setValue(details.retour_investissement_ans || '');
      return;
    }
  }
  // lead_id introuvable (hors fenetre des 500 dernieres lignes, ou ligne
  // d'etape 1 jamais ecrite pour une raison quelconque) -- fail-safe
  // silencieux, n'ecrit rien plutot que de risquer la mauvaise ligne.
}
