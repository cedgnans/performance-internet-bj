from flask import Flask, request
from flask_restx import Api, Resource, fields, Namespace
from flask_sqlalchemy import SQLAlchemy
from flask import Flask, request, jsonify
from flask_cors import CORS
# CORS(app)  Autorise toutes les origines (pour les tests)
CORS(app, resources={r"/*": {"origins": "*"}})  # Permet toutes les origines


from datetime import datetime
from ipwhois import IPWhois
import os

# Initialisation de l'application Flask
app = Flask(__name__)

# Configuration de la base de données SQLite
basedir = os.path.abspath(os.path.dirname(__file__))
app.config['SQLALCHEMY_DATABASE_URI'] = 'sqlite:///' + os.path.join(basedir, 'database.db')
app.config['SQLALCHEMY_TRACK_MODIFICATIONS'] = False

# Initialisation de SQLAlchemy
db = SQLAlchemy(app)

# Configuration de l'API avec Swagger
api = Api(
    app, 
    version='1.0', 
    title='API Performance Réseau',
    description='API pour gérer les mesures de performance réseau',
    doc='/docs/'  # URL de la documentation Swagger
)

# Namespace pour organiser les routes
ns = Namespace('performances', description='Opérations sur les performances réseau')
api.add_namespace(ns)

# Modèles Swagger pour la documentation
performance_model = api.model('Performance', {
    'id': fields.Integer(readonly=True, description='ID unique de la performance'),
    'debit_up': fields.Float(required=True, description='Débit montant en Mbps'),
    'debit_down': fields.Float(required=True, description='Débit descendant en Mbps'),
    'latence': fields.Float(readonly=True, description='Latence moyenne en ms'),
    'jitter': fields.Float(readonly=True, description='Jitter moyen en ms'),
    'perte_paquets': fields.Float(readonly=True, description='Pourcentage de perte de paquets'),
    'asn': fields.String(readonly=True, description='Numéro ASN'),
    'operator': fields.String(readonly=True, description='Opérateur réseau'),
    'ip_client': fields.String(required=True, description='Adresse IP du client'),
    'ip_serveur': fields.String(required=True, description='Adresse IP du serveur'),
    'date': fields.DateTime(readonly=True, description='Date de la mesure')
})

performance_input_model = api.model('PerformanceInput', {
    'debit_up': fields.Float(required=True, description='Débit montant en Mbps'),
    'debit_down': fields.Float(required=True, description='Débit descendant en Mbps'),
    'min_rtt_down': fields.Float(required=True, description='RTT minimum descendant en µs'),
    'min_rtt_up': fields.Float(required=True, description='RTT minimum montant en µs'),
    'rtt_var_up': fields.Float(required=True, description='Variance RTT montant en µs'),
    'rtt_var_down': fields.Float(required=True, description='Variance RTT descendant en µs'),
    'total_retrans_up': fields.Integer(required=True, description='Total retransmissions montant'),
    'total_retrans_down': fields.Integer(required=True, description='Total retransmissions descendant'),
    'segs_out_up': fields.Integer(required=True, description='Segments sortants montant'),
    'segs_out_down': fields.Integer(required=True, description='Segments sortants descendant'),
    'ip_client': fields.String(required=True, description='Adresse IP du client (avec ou sans port)'),
    'ip_serveur': fields.String(required=True, description='Adresse IP du serveur (avec ou sans port)')
})

error_model = api.model('Error', {
    'erreur': fields.String(description='Message d\'erreur')
})


# Modèle de données SQLAlchemy
class Performance(db.Model):
    __tablename__ = 'performance'
    id = db.Column(db.Integer, primary_key=True)
    debit_up = db.Column(db.Float, nullable=False)           # Mbps
    debit_down = db.Column(db.Float, nullable=False)         # Mbps
    latence = db.Column(db.Float, nullable=False)            # ms
    jitter = db.Column(db.Float, nullable=False)             # ms
    perte_paquets = db.Column(db.Float, nullable=False)      # %
    asn = db.Column(db.String(20), nullable=False)           # ex: AS29468
    operator = db.Column(db.String(100), nullable=False)     # opérateur réseau
    ip_client = db.Column(db.String(45), nullable=False)     # IPv4 ou IPv6
    ip_serveur = db.Column(db.String(45), nullable=False)
    date = db.Column(db.DateTime, default=datetime.utcnow)

    def to_dict(self):
        return {
            'id': self.id,
            'debit_up': self.debit_up,
            'debit_down': self.debit_down,
            'latence': self.latence,
            'jitter': self.jitter,
            'perte_paquets': self.perte_paquets,
            'asn': self.asn,
            'operator': self.operator,
            'ip_client': self.ip_client,
            'ip_serveur': self.ip_serveur,
            'date': self.date.isoformat()
        }


# --- Routes de l'API ---

@ns.route('/')
class PerformanceList(Resource):
    @ns.doc('list_performances')
    @ns.marshal_list_with(performance_model)
    def get(self):
        """Récupérer toutes les performances"""
        perfs = Performance.query.all()
        return [p.to_dict() for p in perfs]

    @ns.doc('create_performance')
    @ns.expect(performance_input_model)
    @ns.marshal_with(performance_model, code=201)
    @ns.response(400, 'Données invalides', error_model)
    @ns.response(500, 'Erreur serveur', error_model)
    def post(self):
        """Créer une nouvelle performance"""
        data = request.get_json()
        required_fields = ['debit_up', 'debit_down', 'min_rtt_down', 'min_rtt_up', 'rtt_var_up', 'rtt_var_down', 
                           'total_retrans_up', 'total_retrans_down', 'segs_out_up', 'segs_out_down',
                           'ip_client', 'ip_serveur']
        
        # Vérification des champs requis
        for field in required_fields:
            if field not in data:
                api.abort(400, f'Champ manquant : {field}')

        try:
            ip = data['ip_client'].split(':')[0]  # Retirer le port si présent
            obj = IPWhois(ip)
            res = obj.lookup_rdap(depth=1)

            asn = res.get('asn')
            asn_org = res.get('asn_description')

            nouvelle_perf = Performance(
                debit_up=float(data['debit_up']),
                debit_down=float(data['debit_down']),
                latence=float((data['min_rtt_down'] + data['min_rtt_up']) / 2 / 1000),  # Moyenne des deux min_rtt en ms
                jitter=float((data['rtt_var_up'] + data['rtt_var_down']) / 2 / 1000),  # Moyenne des deux rtt_var en ms
                perte_paquets=float(((data['total_retrans_up'] + data['total_retrans_down']) /
                                    (data['segs_out_up'] + data['segs_out_down'])) * 100),  # en %
                asn=asn if asn else "N/A",
                operator=asn_org if asn_org else "N/A",
                ip_client=data['ip_client'].split(':')[0],  
                ip_serveur=data['ip_serveur'].split(':')[0]  
            )
            db.session.add(nouvelle_perf)
            db.session.commit()

            return nouvelle_perf.to_dict(), 201
        except (ValueError, TypeError) as e:
            api.abort(400, 'Données invalides (types incorrects)')
        except Exception as e:
            api.abort(500, f'Erreur lors du traitement : {str(e)}')


@ns.route('/<int:id>')
@ns.response(404, 'Performance non trouvée', error_model)
@ns.param('id', 'ID de la performance')
class PerformanceItem(Resource):
    @ns.doc('get_performance')
    @ns.marshal_with(performance_model)
    def get(self, id):
        """Récupérer une performance par son ID"""
        perf = Performance.query.get(id)
        if not perf:
            api.abort(404, 'Performance non trouvée')
        return perf.to_dict()

    @ns.doc('delete_performance')
    @ns.response(204, 'Performance supprimée')
    def delete(self, id):
        """Supprimer une performance"""
        perf = Performance.query.get(id)
        if not perf:
            api.abort(404, 'Performance non trouvée')
        db.session.delete(perf)
        db.session.commit()
        return '', 204

    @ns.doc('update_performance')
    @ns.expect(performance_input_model)
    @ns.marshal_with(performance_model)
    @ns.response(400, 'Données invalides', error_model)
    def put(self, id):
        """Mettre à jour une performance"""
        perf = Performance.query.get(id)
        if not perf:
            api.abort(404, 'Performance non trouvée')
        
        data = request.get_json()
        try:
            if 'debit_up' in data:
                perf.debit_up = float(data['debit_up'])
            if 'debit_down' in data:
                perf.debit_down = float(data['debit_down'])
            
            # Recalculer les métriques si les données brutes sont fournies
            if all(field in data for field in ['min_rtt_down', 'min_rtt_up', 'rtt_var_up', 'rtt_var_down']):
                perf.latence = float((data['min_rtt_down'] + data['min_rtt_up']) / 2 / 1000)
                perf.jitter = float((data['rtt_var_up'] + data['rtt_var_down']) / 2 / 1000)
            
            if all(field in data for field in ['total_retrans_up', 'total_retrans_down', 'segs_out_up', 'segs_out_down']):
                perf.perte_paquets = float(((data['total_retrans_up'] + data['total_retrans_down']) /
                                           (data['segs_out_up'] + data['segs_out_down'])) * 100)
            
            db.session.commit()
            return perf.to_dict()
        except (ValueError, TypeError):
            api.abort(400, 'Données invalides (types incorrects)')


# --- Point d'entrée ---
if __name__ == '__main__':
    # Créer les tables si elles n'existent pas
    with app.app_context():
        db.create_all()
    print("✅ Base de données initialisée.")
    print("🚀 Documentation Swagger disponible sur : http://localhost:5000/docs/")
    app.run(debug=True, host='0.0.0.0', port=5000)