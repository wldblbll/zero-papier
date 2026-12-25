// zp-scan sortie.pdf fichier1 [fichier2 ...]     photos ou PDF
// zp-scan --verifier fichier.pdf                 nombre de pages, ou une erreur
//
// Pour chaque photo : redresse le document, blanchit le fond, reconnaît le
// texte, puis écrit un PDF d'une page par photo avec une couche texte
// invisible (cherchable dans Aperçu). Les lignes reconnues sortent en JSON.
// Un PDF garde ses pages telles quelles ; son texte est lu directement, et l'OCR
// ne sert que pour les pages scannées. Aucun appel réseau.
import AppKit
import CoreImage
import CoreImage.CIFilterBuiltins
import CoreText
import PDFKit
import Vision

struct Ligne: Encodable { let t: String; let x, y, w, h: Double; let c: Float }
struct Page: Encodable { let recadre: Bool; let rotation: Int; let largeur, hauteur: Int; let lignes: [Ligne] }
struct Echec: Error, CustomStringConvertible { let description: String }

let contexte = CIContext()
let srgb = CGColorSpace(name: CGColorSpace.sRGB)!
let coteMax: CGFloat = 3000

func origine(_ i: CIImage) -> CIImage {
    i.transformed(by: CGAffineTransform(translationX: -i.extent.minX, y: -i.extent.minY))
}

func charger(_ chemin: String) throws -> CIImage {
    guard let i = CIImage(contentsOf: URL(fileURLWithPath: chemin), options: [.applyOrientationProperty: true])
    else { throw Echec(description: "image illisible : \(chemin)") }
    return origine(i)
}

func rendre(_ i: CIImage) throws -> CGImage {
    guard let c = contexte.createCGImage(i, from: i.extent.integral, format: .RGBA8, colorSpace: srgb)
    else { throw Echec(description: "rendu impossible") }
    return c
}

func limiter(_ i: CIImage) -> CIImage {
    let cote = max(i.extent.width, i.extent.height)
    guard cote > coteMax else { return i }
    let f = CIFilter.lanczosScaleTransform()
    f.inputImage = i; f.scale = Float(coteMax / cote); f.aspectRatio = 1
    return origine(f.outputImage!)
}

/// Redresse la feuille si elle est nettement détectée ; sinon rend la photo entière.
func recadrer(_ i: CIImage) throws -> (CIImage, Bool) {
    let requete = VNDetectDocumentSegmentationRequest()
    try VNImageRequestHandler(ciImage: i).perform([requete])
    guard let d = requete.results?.first, d.confidence > 0.7 else { return (i, false) }
    let (l, h) = (i.extent.width, i.extent.height)
    func p(_ q: CGPoint) -> CGPoint { CGPoint(x: q.x * l, y: q.y * h) }
    let coins = [p(d.topLeft), p(d.topRight), p(d.bottomRight), p(d.bottomLeft)]
    var aire: CGFloat = 0
    for k in 0..<4 { let a = coins[k], b = coins[(k + 1) % 4]; aire += a.x * b.y - b.x * a.y }
    // Un petit quadrilatère est un logo ou un encadré, pas la feuille.
    guard abs(aire) / 2 > 0.2 * l * h else { return (i, false) }
    let f = CIFilter.perspectiveCorrection()
    f.inputImage = i
    f.topLeft = coins[0]; f.topRight = coins[1]; f.bottomRight = coins[2]; f.bottomLeft = coins[3]
    guard let r = f.outputImage, r.extent.width > 200, r.extent.height > 200 else { return (i, false) }
    // Rogner un cheveu : sinon un liseré de table reste sur les bords.
    let marge = 0.006 * min(r.extent.width, r.extent.height)
    return (origine(r.cropped(to: r.extent.insetBy(dx: marge, dy: marge))), true)
}

/// Divise l'image par son propre éclairage : ombres et papier gris deviennent blancs.
func embellir(_ i: CIImage) -> CIImage {
    let cote = max(i.extent.width, i.extent.height)
    let petit = 500 / cote
    let reduit = i.transformed(by: CGAffineTransform(scaleX: petit, y: petit))
    let maxi = CIFilter.morphologyRectangleMaximum()
    maxi.inputImage = reduit.clampedToExtent(); maxi.width = 21; maxi.height = 21
    let flou = CIFilter.gaussianBlur()
    flou.inputImage = maxi.outputImage; flou.radius = 12
    let fond = flou.outputImage!.transformed(by: CGAffineTransform(scaleX: 1 / petit, y: 1 / petit)).cropped(to: i.extent)
    let division = CIFilter.divideBlendMode()
    division.inputImage = fond; division.backgroundImage = i
    let courbe = CIFilter.toneCurve()
    courbe.inputImage = division.outputImage!.cropped(to: i.extent)
    courbe.point0 = CGPoint(x: 0, y: 0); courbe.point1 = CGPoint(x: 0.25, y: 0.12)
    courbe.point2 = CGPoint(x: 0.5, y: 0.45); courbe.point3 = CGPoint(x: 0.75, y: 0.85)
    courbe.point4 = CGPoint(x: 0.92, y: 1)
    let net = CIFilter.unsharpMask()
    net.inputImage = courbe.outputImage; net.radius = 1.5; net.intensity = 0.4
    return net.outputImage!.cropped(to: i.extent)
}

func lire(_ image: CGImage) throws -> [VNRecognizedTextObservation] {
    let r = VNRecognizeTextRequest()
    r.recognitionLevel = .accurate
    r.recognitionLanguages = ["fr-FR", "en-US"]
    r.usesLanguageCorrection = true
    try VNImageRequestHandler(cgImage: image).perform([r])
    return r.results ?? []
}

/// Quart de tour à appliquer (sens direct) pour remettre le texte à l'endroit.
/// Les coins d'une observation suivent le sens de lecture, même à l'envers.
func rotation(_ obs: [VNRecognizedTextObservation], _ l: Int, _ h: Int) -> Int {
    var votes = [0, 0, 0, 0]
    for o in obs {
        guard let t = o.topCandidates(1).first?.string, t.count >= 4 else { continue }
        let dx = (o.topRight.x - o.topLeft.x) * CGFloat(l), dy = (o.topRight.y - o.topLeft.y) * CGFloat(h)
        let quart = Int((atan2(dy, dx) / (.pi / 2)).rounded())
        votes[((-quart % 4) + 4) % 4] += t.count
    }
    let gagnant = votes.indices.max { votes[$0] < votes[$1] }!
    return votes[gagnant] > votes[0] ? gagnant : 0
}

func traiter(_ chemin: String, _ pdf: CGContext) throws -> Page {
    let (feuille, recadre) = try recadrer(try charger(chemin))
    var image = limiter(feuille)
    var brut = try rendre(image)
    var obs = try lire(brut)
    let quart = rotation(obs, brut.width, brut.height)
    if quart != 0 {
        image = origine(image.transformed(by: CGAffineTransform(rotationAngle: CGFloat(quart) * .pi / 2)))
        brut = try rendre(image)
        obs = try lire(brut)
    }
    let (l, h) = (CGFloat(brut.width), CGFloat(brut.height))

    // Passer par un JPEG : PDFKit l'intègre tel quel, le fichier reste léger.
    let bitmap = NSBitmapImageRep(cgImage: try rendre(embellir(image)))
    guard let jpeg = bitmap.representation(using: .jpeg, properties: [.compressionFactor: 0.6]),
          let source = CGImageSourceCreateWithData(jpeg as CFData, nil),
          let visuel = CGImageSourceCreateImageAtIndex(source, 0, nil)
    else { throw Echec(description: "compression impossible") }

    let echelle = 842 / max(l, h)                       // grand côté d'un A4, en points
    var cadre = CGRect(x: 0, y: 0, width: l * echelle, height: h * echelle)
    pdf.beginPage(mediaBox: &cadre)
    pdf.draw(visuel, in: cadre)
    var lignes: [Ligne] = []
    for o in obs {
        guard let c = o.topCandidates(1).first else { continue }
        let b = o.boundingBox
        lignes.append(Ligne(t: c.string, x: b.minX, y: 1 - b.maxY, w: b.width, h: b.height, c: c.confidence))
        poserTexte(c.string, b, cadre, pdf)
    }
    pdf.endPage()
    return Page(recadre: recadre, rotation: quart * 90, largeur: Int(l), hauteur: Int(h), lignes: lignes)
}

/// Écrit une ligne invisible à sa place, pour que le PDF soit cherchable.
func poserTexte(_ texte: String, _ b: CGRect, _ cadre: CGRect, _ pdf: CGContext) {
    let taille = max(b.height * cadre.height * 0.8, 1)
    let police = CTFontCreateWithName("Helvetica" as CFString, taille, nil)
    let ligne = CTLineCreateWithAttributedString(NSAttributedString(string: texte, attributes: [.font: police]))
    let naturelle = CTLineGetTypographicBounds(ligne, nil, nil, nil)
    guard naturelle > 0 else { return }
    pdf.saveGState()
    pdf.setTextDrawingMode(.invisible)
    pdf.translateBy(x: b.minX * cadre.width, y: b.minY * cadre.height + taille * 0.2)
    pdf.scaleBy(x: b.width * cadre.width / naturelle, y: 1)
    pdf.textPosition = .zero
    CTLineDraw(ligne, pdf)
    pdf.restoreGState()
}

let pagesMax = 200

func ouvrirPDF(_ chemin: String) throws -> PDFDocument {
    guard let d = PDFDocument(url: URL(fileURLWithPath: chemin)) else { throw Echec(description: "PDF illisible ou abîmé") }
    if d.isLocked { throw Echec(description: "PDF protégé par un mot de passe") }
    guard d.pageCount > 0 else { throw Echec(description: "PDF sans page") }
    guard d.pageCount <= pagesMax else { throw Echec(description: "PDF trop long (\(d.pageCount) pages, \(pagesMax) au plus)") }
    return d
}

/// Certains PDF ont une couche texte inexploitable (polices sans correspondance).
func lisible(_ t: String) -> Bool {
    let utiles = t.unicodeScalars.filter { !CharacterSet.whitespacesAndNewlines.contains($0) }
    guard utiles.count >= 30 else { return false }
    let connus = utiles.filter { $0.value < 0x250 && CharacterSet.alphanumerics.contains($0) || "€.,;:/-–—'’()°%«»\"+*&@_|#!?=•".unicodeScalars.contains($0) }
    return Double(connus.count) > 0.9 * Double(utiles.count)
}

func traiterPagePDF(_ page: PDFPage, _ pdf: CGContext) throws -> Page {
    let vers = page.transform(for: .cropBox)           // rotation et origine comprises
    let affiche = page.bounds(for: .cropBox).applying(vers)
    var cadre = CGRect(x: 0, y: 0, width: affiche.width, height: affiche.height)
    guard cadre.width > 10, cadre.height > 10 else { throw Echec(description: "page de PDF vide") }
    var lignes: [Ligne] = []
    var ocr: [(String, CGRect)] = []
    if lisible(page.string ?? ""), let tout = page.selection(for: page.bounds(for: .cropBox)) {
        for s in tout.selectionsByLine() {
            let t = (s.string ?? "").trimmingCharacters(in: .whitespacesAndNewlines)
            let b = s.bounds(for: page).applying(vers)
            guard !t.isEmpty, b.width > 0 else { continue }
            lignes.append(Ligne(t: t, x: (b.minX - affiche.minX) / cadre.width, y: 1 - (b.maxY - affiche.minY) / cadre.height,
                                w: b.width / cadre.width, h: b.height / cadre.height, c: 1))
        }
    } else {
        let f = coteMax / max(cadre.width, cadre.height)
        let vue = page.thumbnail(of: CGSize(width: cadre.width * f, height: cadre.height * f), for: .cropBox)
        guard let image = vue.cgImage(forProposedRect: nil, context: nil, hints: nil) else { throw Echec(description: "page de PDF illisible") }
        for o in try lire(image) {
            guard let c = o.topCandidates(1).first else { continue }
            let b = o.boundingBox
            lignes.append(Ligne(t: c.string, x: b.minX, y: 1 - b.maxY, w: b.width, h: b.height, c: c.confidence))
            ocr.append((c.string, b))
        }
    }
    pdf.beginPage(mediaBox: &cadre)
    pdf.saveGState()
    page.draw(with: .cropBox, to: pdf)
    pdf.restoreGState()
    for (t, b) in ocr { poserTexte(t, b, cadre, pdf) }
    pdf.endPage()
    return Page(recadre: false, rotation: 0, largeur: Int(cadre.width), hauteur: Int(cadre.height), lignes: lignes)
}

let args = Array(CommandLine.arguments.dropFirst())
guard args.count >= 2 else {
    FileHandle.standardError.write(Data("usage : zp-scan sortie.pdf fichier [fichier ...]\n".utf8)); exit(2)
}
do {
    if args[0] == "--verifier" { print(try ouvrirPDF(args[1]).pageCount); exit(0) }
    guard let pdf = CGContext(URL(fileURLWithPath: args[0]) as CFURL, mediaBox: nil, nil)
    else { throw Echec(description: "PDF impossible à créer") }
    var pages: [Page] = []
    for chemin in args.dropFirst() {
        guard chemin.hasSuffix(".pdf") else { try autoreleasepool { pages.append(try traiter(chemin, pdf)) }; continue }
        let source = try ouvrirPDF(chemin)
        for n in 0..<source.pageCount {
            try autoreleasepool { if let p = source.page(at: n) { pages.append(try traiterPagePDF(p, pdf)) } }
        }
    }
    pdf.closePDF()
    FileHandle.standardOutput.write(try JSONEncoder().encode(pages))
} catch {
    FileHandle.standardError.write(Data("zp-scan : \(error)\n".utf8)); exit(1)
}
