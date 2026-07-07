class AnalyticsHandlerBase:
    """Base class for analytics handlers.
    
    Subclasses must implement perform_validation and generate_analytics_url methods.
    """
    code = None

    def perform_validation(self, handler_args: dict) -> None:
        """Validate handler arguments.
        
        Args:
            handler_args: Dictionary containing handler configuration arguments
            
        Raises:
            ValueError: If validation fails
        """
        pass

    def generate_analytics_url(self, instance: "AnalyticsConfig", mappings: dict) -> str:
        """Generate the analytics URL for the given instance.
        
        Args:
            instance: The AnalyticsConfig instance
            mappings: Mapping of variables to their values
            
        Returns:
            A URL string to the analytics dashboard
        """
        pass
